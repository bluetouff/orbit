"""No privilege, package management, network or systemd operations in tests."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

with patch.object(sys, 'path', [str(Path(__file__).parents[1] / 'scripts'), *sys.path]):
    import deploy_sentiment as deploy


REV = 'a' * 40


class DeployPilotTests(unittest.TestCase):
    def test_exact_revision_and_clean_checkout_required(self):
        for result in (['b'*40], [REV, ' M file']):
            with patch.object(deploy.front, 'git', side_effect=result), self.assertRaises(ValueError):
                deploy.plan(REV)

    def test_read_only_preflight_and_verified_release_before_install(self):
        args = argparse.Namespace(revision=REV, apply=False, install_client=False)
        calls = []
        def execute(cmd, **kwargs):
            calls.append('verify' if cmd[0].endswith('analyze') else 'apply' if '--apply' in cmd else 'preflight')
        with patch.object(deploy, 'plan', return_value={}), patch.object(deploy, 'client_ready', return_value=True), \
                patch.object(deploy, 'ensure_client', side_effect=lambda _: calls.append('client')), \
                patch.object(deploy, 'start_pilot', side_effect=lambda _: calls.append('pilot')), \
                patch.object(deploy.os, 'geteuid', return_value=0), patch.object(deploy.subprocess, 'run', side_effect=execute):
            deploy.run(args)
            self.assertEqual(calls, ['preflight', 'verify'])
            calls.clear()
            args.apply = True
            deploy.run(args)
            self.assertEqual(calls, ['preflight', 'verify', 'client', 'apply', 'pilot'])
            with patch.object(deploy.subprocess, 'run', side_effect=[None, None, subprocess.CalledProcessError(1, 'release')]):
                with self.assertRaises(subprocess.CalledProcessError):
                    deploy.run(args)
            self.assertEqual(calls.count('pilot'), 1)

    def test_install_requires_explicit_flag_and_never_upgrades(self):
        with patch.object(deploy, 'client_ready', side_effect=[False, False, True, True]), \
                patch.object(deploy.subprocess, 'run') as command:
            with self.assertRaises(ValueError):
                deploy.ensure_client(False)
            command.assert_not_called()
            deploy.ensure_client(True)
            deploy.ensure_client(True)
            command.assert_called_once()
            args = command.call_args.args[0]
            self.assertIn('--no-upgrade', args)
            self.assertIn('--no-remove', args)
            self.assertEqual(args[-2:], ['install', 'python3-websockets'])

    def test_no_overwrite_symlink_or_existing_service(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(deploy.release, 'systemctl') as ctl:
            path = Path(tmp) / 'unsafe'
            path.write_bytes(b'old')
            other = path.with_suffix('.link')
            other.symlink_to(path)
            for target in (path, other):
                with self.assertRaises(ValueError):
                    deploy.start_pilot({target: b'new'})
            self.assertEqual(path.read_bytes(), b'old')
            ctl.assert_not_called()

    def test_isolation_and_readiness_are_required(self):
        properties = dict(FragmentPath=str(deploy.release.UNIT_DIR / deploy.UNIT), DropInPaths='', DynamicUser='yes',
                          ProtectSystem='strict', EnvironmentFiles='', ActiveState='active',
                          StatusText='Private pilot started 2026-01-01T00:00:00+00:00 ends 2026-01-15T00:00:00+00:00 posts=1 days=0/14')
        with patch.object(deploy.release, 'property_value', side_effect=lambda unit, prop: properties[prop]), \
                patch.object(deploy.release, 'systemctl') as ctl:
            deploy.start_pilot({})
            ctl.assert_called_with('enable', '--now', deploy.UNIT)
            properties['StatusText'] = ''
            with self.assertRaisesRegex(ValueError, 'verified'):
                deploy.start_pilot({})
            properties['EnvironmentFiles'] = 'unexpected'
            ctl.reset_mock()
            with self.assertRaisesRegex(ValueError, 'isolation'):
                deploy.start_pilot({})
            ctl.assert_called_once_with('daemon-reload')

    def test_unit_is_independent_and_bounded(self):
        body = (deploy.front.REPO / 'deploy' / deploy.UNIT).read_text()
        for line in ('Type=notify', 'DynamicUser=yes', 'StateDirectoryMode=0700', 'UMask=0077', 'ProtectSystem=strict',
                     'RuntimeMaxSec=14d', 'CPUQuota=25%', 'MemoryMax=128M', 'Restart=on-failure',
                     'InaccessiblePaths=-/etc/orbit -/var/lib/orbit -/var/www'):
            self.assertIn(line, body.splitlines())
        self.assertNotIn('EnvironmentFile', body)
        self.assertNotIn('orbit-snapshot.', body)
