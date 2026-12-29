#!/usr/bin/env python3
"""Install the isolated hourly collector alongside the standard Orbit release."""
import argparse
import os
import re
import subprocess

import deploy_front as front
import deploy_release as release
from deploy_sentiment import PYTHON, client_ready

UNIT = 'orbit-social.service'


def plan(revision):
    # The normal release preflight also checks the provider profile and timer.
    release.preflight(revision)
    if release.read_installed('collection.profile') != release.DEMO_PROFILE:
        raise ValueError('Expected an existing demo-250-v1 installation')
    if not client_ready():
        raise ValueError('Verified Debian WebSocket client required')
    if release.property_value('orbit-bluesky.service', 'ActiveState') != 'inactive':
        raise ValueError('Wait for the independent pilot to finish')
    files = {}
    for parent, name, source in ((release.INSTALL, 'orbit_bluesky.py', 'orbit_bluesky.py'),
                                 (release.INSTALL, 'orbit_stream.py', 'orbit_stream.py'),
                                 (release.UNIT_DIR, UNIT, 'deploy/'+UNIT)):
        if not parent.is_dir() or parent.stat().st_uid or parent.stat().st_mode & 0o022:
            raise ValueError('Unsafe installation directory')
        target = front.target(parent, name)
        body = (front.git('show', revision+':'+source)+'\n').encode()
        if target.exists():
            if (not target.is_file() or target.stat().st_uid or target.stat().st_mode & 0o022
                    or target.read_bytes() != body):
                raise ValueError('Unexpected existing collector file')
        elif name == 'orbit_bluesky.py':
            raise ValueError('Existing verified pilot module required')
        else:
            files[target] = body
    installed = release.systemctl('list-unit-files', '--type=service', '--no-legend', '--no-pager')
    if any(line.split()[:1] == [UNIT] for line in installed.splitlines()):
        verify_unit()
        if files:
            raise ValueError('Incomplete existing service')
    subprocess.run(['/usr/bin/systemd-analyze', 'verify', str(front.REPO/'deploy'/UNIT)], check=True, timeout=30)
    return files


def verify_unit():
    expected = dict(FragmentPath=str(release.UNIT_DIR/UNIT), DropInPaths='', EnvironmentFiles='',
                    Type='notify', DynamicUser='yes', ProtectSystem='strict', NoNewPrivileges='yes',
                    StateDirectory='orbit-social', RuntimeDirectory='orbit-social')
    if any(release.property_value(UNIT, k) != v for k, v in expected.items()):
        raise ValueError('Unexpected hourly unit or overrides')


def run(args):
    if args.apply and os.geteuid() != 0:
        raise ValueError('Administrator activation required')
    files = plan(args.revision)
    if not args.apply:
        print('Read-only checks passed. Hourly collector ready for activation.')
        return
    for target, body in files.items():
        if target.is_symlink() or target.exists():
            raise ValueError('Collector target changed')
        front.atomic_write(target, body)
    release.systemctl('daemon-reload')
    verify_unit()
    active = release.property_value(UNIT, 'ActiveState') == 'active'
    enabled = release.property_value(UNIT, 'UnitFileState') == 'enabled'
    print('Independent collector stop: sudo systemctl disable --now '+UNIT, flush=True)
    try:
        if not active:
            release.systemctl('start', UNIT)
        status = release.property_value(UNIT, 'StatusText')
        if (release.property_value(UNIT, 'ActiveState') != 'active'
                or not re.fullmatch(r'Jetstream (east|west) hours=\d+ failures=\d+', status)):
            raise ValueError('No verified Jetstream event')
        if not enabled:
            release.systemctl('enable', UNIT)
        print(status, flush=True)
        subprocess.run([PYTHON, str(front.REPO/'scripts/deploy_release.py'),
                        '--revision', args.revision, '--apply'], check=True)
    except BaseException:
        if not active:
            release.systemctl('stop', UNIT)
        if not enabled:
            release.systemctl('disable', UNIT)
        raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--revision', required=True)
    parser.add_argument('--apply', action='store_true')
    try:
        run(parser.parse_args())
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise SystemExit(str(error) if type(error) is ValueError else type(error).__name__) from None
