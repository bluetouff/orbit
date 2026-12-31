#!/usr/bin/env python3
"""Install only the isolated seven-day pilot. Never run the public release."""
import argparse
import datetime as dt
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
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import deploy_front as front
from deploy_release import UNIT_DIR, property_value, systemctl

UNIT = 'orbit-slinky.service'
INSTALL = Path('/opt/orbit-slinky')
PREVIOUS = {None: '2032f56feaec62b6b11423ca6d4be00f466e5d38',
            '2': '3f37d9a05f11368644d53f1388b4781d15338a07',
            '3': '4d13b25388a003caabbf7937b9d260e8bbbab4d0',
            '4': '7082fec2f244e7fd1b7cea0300ae9b98de90d8a7',
            '5': 'aedc49543f8461771babc0e5f3e1d2df67d45f6b'}
MODULES = ('orbit_slinky.py', 'orbit_slinky_stats.py', 'orbit_spreads.py', 'orbit_venues.py',
           'orbit_fragmentation.py', 'orbit_tao.py')
# SHA-256 of the executables extracted after verifying ARCHIVES below.
EXECUTABLES = {
    'x86_64': 'e4ab4a2363aef335b068aacf821dcefd82852fbc94d094728f1a823a9d4fbfa8',
    'aarch64': '8ceea0c56652ac839780e01879d7fef582fedf1a42dfa84b55277f155b0e6e34',
}
STATUS = re.compile(r'Private study slots=(\d+) comparisons=(\d+) seen CEX/CEX=[0-5]/5 '
                    r'CEX/DEX=[0-2]/2 ends=(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)(?: v([23456]) verified=(\d+))?')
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
                or not STATUS.fullmatch(status)):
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


def running():
    verify_unit()
    match = STATUS.fullmatch(property_value(UNIT, 'StatusText'))
    if (not match or property_value(UNIT, 'ActiveState') != 'active'
            or property_value(UNIT, 'UnitFileState') != 'enabled'):
        raise ValueError('Expected the active, enabled private pilot')
    return match


def installed(path, limit):
    meta = path.lstat()
    if (path.is_symlink() or not path.is_file() or meta.st_uid != 0 or meta.st_nlink != 1
            or meta.st_mode & 0o022 or not 0 < meta.st_size <= limit):
        raise ValueError('Refused unexpected pilot file')
    return path.read_bytes()


def upgrade(files):
    """Update only a recognized running pilot. Never open its state as root."""
    before = running()
    binary_path = front.target(INSTALL, 'slinky')
    if hashlib.sha256(installed(binary_path, 200_000_000)).hexdigest() != EXECUTABLES.get(platform.machine()):
        raise ValueError('Unexpected installed executable')
    old = {}
    for path, data in files.items():
        if ((path.name == 'orbit_venues.py' and not before[4]) or
                (path.name == 'orbit_fragmentation.py' and before[4] not in ('4', '5', '6')) or
                (path.name == 'orbit_tao.py' and before[4] != '6')):
            if path.exists() or path.is_symlink():
                raise ValueError('Unexpected additional module')
            old[path] = None
            continue
        body = installed(path, 500_000)
        relative = 'deploy/'+UNIT if path.name == UNIT else path.name
        expected = data if before[4] == '6' else (front.git('show', PREVIOUS[before[4]]+':'+relative)+'\n').encode()
        if body != expected or (path.name == UNIT and body != data):
            raise ValueError('Unrecognized pilot installation')
        if body != data:
            old[path] = body
    if before[4] == '6':
        print(before[0])
        return
    deadline = dt.datetime.strptime(before[3], '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=dt.timezone.utc).timestamp()
    # Sampling reserves a slot, then takes up to 65 s plus 20 s for checks.
    # Switch in the idle part of a slot, so a restart never truncates a burst.
    now = time.time()
    phase = (now-deadline) % 300
    wait = 0 if 100 <= phase <= 265 else (100-phase) % 300
    if deadline-now < wait+120:
        raise ValueError('Too close to the original study deadline')
    if wait:
        print(f'Waiting {wait:.0f}s for the private collector to be idle.', flush=True)
        time.sleep(wait)
    ready = running()
    if ready[3] != before[3] or ready[4] != before[4] or not 95 <= (time.time()-deadline) % 300 <= 270:
        raise ValueError('Study window changed')
    systemctl('stop', UNIT)
    try:
        for path in old:
            front.atomic_write(path, files[path])
        systemctl('start', UNIT)
        after = running()
        if (after[4] != '6' or after[3] != ready[3] or int(after[5]) < int(ready[5] or 0) or int(after[1]) < int(ready[1])
                or int(after[2]) < int(ready[2])):
            raise ValueError('Study continuity check failed')
    except BaseException:
        systemctl('stop', UNIT)
        for path, data in old.items():
            if data is None:
                path.unlink(missing_ok=True)
            else:
                front.atomic_write(path, data)
        systemctl('start', UNIT)
        if running()[3] != ready[3]:
            raise ValueError('Check pilot recovery')
        print('Previous pilot code restored.', file=sys.stderr)
        raise
    print(after[0])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--revision', required=True)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--download', action='store_true', help='Write a verified archive to stdout as an ordinary user')
    action.add_argument('--apply', action='store_true', help='Verify stdin again, then activate the pilot as root')
    action.add_argument('--upgrade', action='store_true', help='Upgrade the running private pilot in place as root')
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
        files = plan(args.revision)
        if args.upgrade:
            upgrade(files)
        else:
            install(files, binary(sys.stdin.buffer.read(LIMIT+1)))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, tarfile.TarError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error) if type(error) is ValueError else type(error).__name__) from None
