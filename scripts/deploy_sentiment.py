#!/usr/bin/env python3
"""Run the standard Orbit release, then start the isolated, time-limited pilot."""
import argparse
import os
import re
import subprocess

import deploy_release as release
import deploy_front as front

UNIT = 'orbit-bluesky.service'
SCRIPT = 'orbit_bluesky.py'
PYTHON = '/usr/bin/python3'


def plan(revision):
    if (not front.SHA.fullmatch(revision) or front.git('rev-parse', 'HEAD') != revision
            or front.git('status', '--porcelain')):
        raise ValueError('Expected a clean checkout at the exact revision')
    targets = {}
    for parent, name, source in ((release.INSTALL, SCRIPT, SCRIPT),
                                 (release.UNIT_DIR, UNIT, 'deploy/' + UNIT)):
        if not parent.is_dir() or parent.stat().st_uid or parent.stat().st_mode & 0o022:
            raise ValueError('Unsafe installation directory')
        target = front.target(parent, name)
        body = (front.git('show', revision + ':' + source) + '\n').encode()
        if target.exists() and (not target.is_file() or target.stat().st_uid
                                or target.stat().st_mode & 0o022 or target.read_bytes() != body):
            raise ValueError('Refusing to overwrite an existing pilot installation')
        targets[target] = body
    installed = release.systemctl('list-unit-files', '--type=service', '--no-legend', '--no-pager')
    if any(line.split()[:1] == [UNIT] for line in installed.splitlines()):
        if (release.property_value(UNIT, 'DropInPaths')
                or release.property_value(UNIT, 'FragmentPath') != str(release.UNIT_DIR / UNIT)):
            raise ValueError('Unexpected pilot unit or overrides')
    return targets


def client_ready():
    command = ('from websockets.legacy.client import Connect\n'
               'assert callable(Connect.handle_redirect)')
    return subprocess.run([PYTHON, '-I', '-B', '-c', command], capture_output=True, timeout=15).returncode == 0


def ensure_client(install):
    if client_ready():
        return
    if not install:
        raise ValueError('The pilot needs Debian python3-websockets. Use --install-client to install it.')
    subprocess.run(['/usr/bin/apt-get', '--no-install-recommends', '--no-upgrade', '--no-remove',
                    'install', 'python3-websockets'], check=True)
    if not client_ready():
        raise ValueError('Unsupported WebSocket client. Release not activated.')


def start_pilot(targets):
    for target, body in targets.items():
        if target.is_symlink() or (target.exists() and target.read_bytes() != body):
            raise ValueError('Pilot target changed during release')
        if not target.exists():
            front.atomic_write(target, body)
    release.systemctl('daemon-reload')
    if (release.property_value(UNIT, 'FragmentPath') != str(release.UNIT_DIR / UNIT)
            or release.property_value(UNIT, 'DropInPaths')
            or release.property_value(UNIT, 'DynamicUser') != 'yes'
            or release.property_value(UNIT, 'ProtectSystem') != 'strict'
            or release.property_value(UNIT, 'EnvironmentFiles')):
        raise ValueError('Pilot isolation check failed')
    print('Pilot stop: sudo systemctl disable --now ' + UNIT, flush=True)
    # Type=notify reports readiness only after receiving a valid Jetstream event.
    release.systemctl('enable', '--now', UNIT)
    status = release.property_value(UNIT, 'StatusText')
    if not re.fullmatch(r'Private pilot started [0-9T+:-]+ ends [0-9T+:-]+ posts=\d+ days=\d+/14', status):
        raise ValueError('No verified pilot status')
    if release.property_value(UNIT, 'ActiveState') != 'active' and not status.endswith('days=14/14'):
        raise ValueError('Pilot not active')
    print(status, flush=True)


def run(args):
    if args.apply and os.geteuid() != 0:
        raise ValueError('Administrator activation required')
    if args.install_client and not args.apply:
        raise ValueError('--install-client requires --apply')
    targets = plan(args.revision)
    command = [PYTHON, str(front.REPO / 'scripts/deploy_release.py'), '--revision', args.revision]
    subprocess.run(command, check=True)
    subprocess.run(['/usr/bin/systemd-analyze', 'verify', str(front.REPO / 'deploy' / UNIT)], check=True, timeout=30)
    if not args.apply:
        print('Pilot client ready.' if client_ready() else 'Pilot needs Debian python3-websockets at activation.')
        return
    ensure_client(args.install_client)
    subprocess.run([*command, '--apply'], check=True)
    try:
        start_pilot(targets)
    except Exception:
        print('Orbit release verified. Pilot unconfirmed. Check systemctl status ' + UNIT + '.')
        raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--revision', required=True)
    parser.add_argument('--apply', action='store_true')
    parser.add_argument('--install-client', action='store_true',
                        help='Allow Debian to install python3-websockets if required')
    try:
        run(parser.parse_args())
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error) if type(error) is ValueError else type(error).__name__) from None
