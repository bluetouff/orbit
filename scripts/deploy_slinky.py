#!/usr/bin/env python3
"""Install only the isolated seven-day pilot. Never run the public release."""
import argparse
import fcntl
import hashlib
import io
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tarfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import deploy_front as front
from deploy_release import UNIT_DIR, property_value, systemctl

UNIT = 'orbit-slinky.service'
INSTALL = Path('/opt/orbit-slinky')
MODULES = ('orbit_slinky.py', 'orbit_slinky_stats.py', 'orbit_spreads.py')
LIMIT = 32_000_000
# https://github.com/dydxprotocol/slinky/releases/tag/v1.3.6
ARCHIVES = {
    'x86_64': ('amd64', 'c253a163b46226477674d80bebb1af63afe9865e525065bcfb8557b88ff0215e'),
    'aarch64': ('arm64', '1a877f95f33c66ff7f53bb6cc6141ff5e8f702c290fea4ea819b9c781e605867'),
}


def archive():
    if platform.system() != 'Linux' or platform.machine() not in ARCHIVES:
        raise ValueError('Expected Linux amd64 or arm64')
    arch, digest = ARCHIVES[platform.machine()]
    return 'slinky-1.3.6-linux-'+arch, digest


def verify(raw):
    name, expected = archive()
    if len(raw) > LIMIT or hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError('Refused Slinky archive: unexpected SHA-256')
    return name


def binary(raw):
    name = verify(raw)
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as package:
        members = [m for m in package if m.name == name+'/slinky']
        if len(members) != 1 or not members[0].isfile() or not 1_000_000 < members[0].size <= 200_000_000:
            raise ValueError('Unexpected executable in archive')
        with package.extractfile(members[0]) as source:
            return source.read()


def trusted(path):
    if (path.resolve() != path or not path.is_dir() or path.stat().st_uid != 0
            or path.stat().st_mode & 0o022):
        raise ValueError('Unsafe installation directory')


def plan(revision):
    if (not front.SHA.fullmatch(revision) or front.git('rev-parse', 'HEAD') != revision
            or front.git('status', '--porcelain')):
        raise ValueError('Expected a clean checkout at the exact revision')
    trusted(INSTALL.parent)
    trusted(UNIT_DIR)
    if INSTALL.exists() or INSTALL.is_symlink():
        trusted(INSTALL)
        if {p.name for p in INSTALL.iterdir()} - {*MODULES, 'slinky'}:
            raise ValueError('Unexpected installation contents')
    files = {}
    for name in (*MODULES, UNIT):
        path = front.target(UNIT_DIR if name == UNIT else INSTALL, name)
        relative = 'deploy/'+name if name == UNIT else name
        body = (front.git('show', revision+':'+relative)+'\n').encode()
        files[path] = body
    subprocess.run(['/usr/bin/systemd-analyze', 'verify', str(front.REPO/'deploy'/UNIT)],
                   check=True, timeout=30, stdout=sys.stderr)
    return files


def verify_unit():
    expected = dict(FragmentPath=str(UNIT_DIR/UNIT), DropInPaths='', EnvironmentFiles='',
                    Type='notify', DynamicUser='yes', ProtectSystem='strict', NoNewPrivileges='yes',
                    StateDirectory='orbit-slinky', RuntimeDirectory='orbit-slinky')
    if any(property_value(UNIT, k) != v for k, v in expected.items()):
        raise ValueError('Unexpected pilot unit or overrides')


def install(files, exe):
    files[front.target(INSTALL, 'slinky')] = exe
    for path, data in files.items():
        if path.exists() and (not path.is_file() or path.stat().st_uid or path.stat().st_nlink != 1
                              or path.stat().st_mode & 0o022 or path.stat().st_size != len(data)
                              or path.read_bytes() != data):
            raise ValueError('Refusing to overwrite an existing installation')
    if (UNIT_DIR/UNIT).exists():
        verify_unit()
    else:
        installed = systemctl('list-unit-files', '--type=service', '--no-legend', '--no-pager')
        if any(line.split()[:1] == [UNIT] for line in installed.splitlines()):
            raise ValueError('Pilot service name already used')
    INSTALL.mkdir(mode=0o755, exist_ok=True)
    trusted(INSTALL)
    # Install the service last, after all code and the pinned binary are present.
    for path in sorted(files, key=lambda p: p.name == UNIT):
        if not path.exists():
            front.atomic_write(path, files[path])
        path.chmod(0o755 if path.name == 'slinky' else 0o644)
    systemctl('daemon-reload')
    verify_unit()
    active = property_value(UNIT, 'ActiveState') == 'active'
    enabled = property_value(UNIT, 'UnitFileState') == 'enabled'
    try:
        if not active:
            systemctl('start', UNIT)
        status = property_value(UNIT, 'StatusText')
        if status == 'Private study complete':
            print('The original seven-day window has ended. No new collection.')
            return
        if (property_value(UNIT, 'ActiveState') != 'active'
                or not re.fullmatch(r'Private study slots=\d+ comparisons=\d+ seen CEX/CEX=[0-5]/5 '
                                    r'CEX/DEX=[0-2]/2 ends=\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ', status)):
            raise ValueError('No verified pilot status')
        if not enabled:
            systemctl('enable', UNIT)
        print(status)
        if ' comparisons=0 ' in status:
            print('Waiting for compatible observations. Check the private report after the next cycle.')
    except BaseException:
        if not active:
            systemctl('stop', UNIT)
        if not enabled:
            systemctl('disable', UNIT)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--revision', required=True)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--download', action='store_true', help='Write a verified archive to stdout as an ordinary user')
    action.add_argument('--apply', action='store_true', help='Verify stdin again, then activate the pilot as root')
    args = parser.parse_args()
    if args.download:
        if os.geteuid() == 0 or sys.stdout.isatty():
            raise ValueError('Redirect the unprivileged download to a temporary file')
        plan(args.revision)
        name, _ = archive()
        url = 'https://github.com/dydxprotocol/slinky/releases/download/v1.3.6/'+name+'.tar.gz'
        raw = subprocess.check_output(['/usr/bin/curl', '-q', '-fsSL', '--proto', '=https',
                                       '--proto-redir', '=https', '--max-time', '90',
                                       '--max-filesize', str(LIMIT), url], timeout=95)
        verify(raw)
        sys.stdout.buffer.write(raw)
        return
    if os.geteuid() != 0:
        raise ValueError('Administrator activation required')
    with os.fdopen(os.open('/run/orbit-slinky-install.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), 'r+b') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        install(plan(args.revision), binary(sys.stdin.buffer.read(LIMIT+1)))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, tarfile.TarError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error) if type(error) is ValueError else type(error).__name__) from None
