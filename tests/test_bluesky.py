"""Synthetic feed, time and systemd fixtures. Never open a socket to a provider."""
import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import orbit_bluesky as b

NOW = 1767225600


def event(seq, text='Bitcoin bullish', author='test-user', key='test-record', operation='create', **fields):
    payload = {'$type': 'network.bsky.jetstream.subscribeEvents#commit', 'seq': seq, 'time': b.utc(NOW),
               'collection': b.COLLECTION, 'operation': operation, 'rkey': key, 'did': 'did:plc:' + author,
               'record': {'text': text}, **fields}
    if operation == 'delete':
        del payload['record']
    return json.dumps({'payload': payload})


class PilotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pilot = b.Pilot(self.root, NOW)
        self.state = self.pilot.state

    def test_explicit_cues_ambiguous_names_unknown_and_promotion(self):
        for text in ['un sol neutre', 'click this link', '@bitcoin.example', 'https://example.org/ethereum',
                     'Ada et Tao', 'AAVE is a dialect', 'Doge in politics']:
            self.assertIsNone(b.classify(text))
        self.assertEqual(b.classify('Giveaway $BTC bullish'), 'filtered')
        self.assertEqual(b.classify('Bitcoin Ethereum $LINK $SOL'), 'filtered')
        for text, tone in [('Bitcoin haussier', 'bullish'), ('$TAO baissière', 'bearish'), ('$UNI neutre', 'neutral'),
                           ('Is BTC bullish?', 'unknown'), ('ETH news', 'unknown'), ('not bullish on Bitcoin', 'unknown'),
                           ('BTC bullish ETH bearish', 'unknown'), ('BTC bullish bearish', 'unknown')]:
            self.assertEqual(b.classify(text)[1], tone)

    def test_no_raw_data_or_identity_survives_and_edits_are_reconciled(self):
        first = event(11, 'my personal observation $LINK bullish')
        self.assertTrue(b.ingest(self.state, first, NOW))
        self.assertFalse(b.ingest(self.state, first, NOW))
        self.pilot.save(NOW)
        for file in (self.pilot.report, self.pilot.path):
            self.assertEqual(file.stat().st_mode & 0o777, 0o600)
            for raw in ('my personal observation', 'test-user', 'test-record', 'did:plc'):
                self.assertNotIn(raw, file.read_text())
        self.assertNotIn(self.state['window']['salt'], self.pilot.report.read_text())
        restored = b.Pilot(self.root, NOW+10)
        self.assertEqual(restored.state['cursor'], 11)
        b.ingest(restored.state, event(12, '$SOL bearish', operation='update'), NOW+12)
        result = b.summarize(restored.state['window'], False, [])
        self.assertEqual(result['assets']['SOL']['tone_counts']['bearish'], 1)
        self.assertEqual(result['assets']['LINK']['mentions'], 0)
        b.ingest(restored.state, event(13, operation='delete'), NOW+13)
        self.assertFalse(restored.state['window']['posts'])

    def test_bad_envelopes_fail_closed_and_never_advance_cursor(self):
        for message in ('{', '[]', '{}', b'\xff', event(True), event(1, None), event(2, '\ud800'),
                        event(3, operation='bogus'), event(4, time=b.utc(NOW-181)),
                        event(5, time=b.utc(NOW+61)), event(6, collection='other'), event(7, 'x'*3001)):
            self.assertFalse(b.ingest(self.state, message, NOW))
        self.assertEqual(self.state['cursor'], 0)
        self.assertEqual(self.state['window']['received'], 0)

    def test_concentration_repetition_conflict_and_overflow(self):
        for n in range(1, 13):
            b.ingest(self.state, event(n, 'BTC bullish', key=str(n)), NOW)
        b.ingest(self.state, event(14, 'BTC bullish https://example.net', 'second'), NOW)
        b.ingest(self.state, event(15, 'BTC bullish today', 'third'), NOW)
        b.ingest(self.state, event(16, 'BTC bearish now', 'third', 'new'), NOW)
        day = self.state['window']
        with patch.object(b, 'MAX_MATCHES', 15):
            b.ingest(self.state, event(17, 'ETH bullish', 'fourth'), NOW)
        day['active_seconds'] = b.DAY
        result = b.summarize(day, True, [])
        self.assertEqual(result['overflow'], 1)
        self.assertFalse(result['covered'])
        self.assertEqual(result['duplicates'], 12)
        row = result['assets']['BTC']
        self.assertEqual(row['largest_author_share'], .8)
        self.assertEqual(row['authors'], 3)
        self.assertEqual(row['classified'], 0)
        self.assertIsNone(row['balance'])

    def test_coverage_gate_and_seven_complete_days(self):
        day = self.state['window']
        for n in range(1, 30):
            b.ingest(self.state, event(n, f'Bitcoin bullish opinion {n}', str(n)), NOW)
        day['active_seconds'] = b.DAY
        self.assertIsNone(b.summarize(day, True, [])['assets']['BTC']['balance'])
        b.ingest(self.state, event(30, 'BTC bearish today', 'thirty'), NOW)
        self.assertIsNone(b.summarize(day, False, [])['assets']['BTC']['balance'])
        good = b.summarize(day, True, [])
        self.assertAlmostEqual(good['assets']['BTC']['balance'], 28/30)
        current = b.summarize(day, True, [good]*7)
        self.assertEqual(current['assets']['BTC']['relative_mentions'], 1)
        self.assertIsNone(current['assets']['ETH']['relative_mentions'])
        day['active_seconds'] = .89*b.DAY
        gap = b.summarize(day, True, [])
        self.assertFalse(gap['assets']['BTC']['eligible'])
        day['active_seconds'] = b.DAY
        self.assertIsNone(b.summarize(day, True, [good]*6+[gap])['assets']['BTC']['relative_mentions'])

    def test_restarts_rotate_keys_keep_deadline_and_retire_even_offline(self):
        salt = self.state['window']['salt']
        b.ingest(self.state, event(1), NOW)
        self.pilot.save(NOW+20)
        restored = b.Pilot(self.root, NOW + b.DAY * 2)
        self.assertEqual(restored.deadline, NOW + b.DAY * 14)
        self.assertEqual(len(restored.state['history']), 2)
        self.assertNotIn(salt, restored.path.read_text())
        self.assertFalse(restored.state['window']['posts'])
        self.assertTrue(restored.tick(restored.deadline-1))
        self.assertFalse(restored.tick(restored.deadline))
        again = b.Pilot(self.root, restored.deadline+999)
        report = json.loads(again.report.read_text())
        self.assertTrue(report['finished'])
        self.assertFalse(report['publication'])
        self.assertEqual(len(report['days']), 14)
        self.assertIsNone(report['current'])
        self.assertNotIn('salt', again.path.read_text())
        self.assertEqual(report['eligible_days']['BTC'], 0)
        again.path.unlink()
        with self.assertRaises(ValueError):
            b.Pilot(self.root, restored.deadline+1000)

    def test_ready_only_after_valid_event_and_resume_with_sequence(self):
        b.ingest(self.state, event(1), NOW)
        class Socket:
            subprotocol = 'xrpc.v1.json'
            messages = iter(['{}', event(1), event(2)])
            async def __aenter__(self):
                return self
            async def __aexit__(self, *exc):
                return False
            async def recv(self):
                for message in self.messages:
                    return message
                raise asyncio.CancelledError
        with patch.object(b, 'connector') as connector, patch.object(b, 'notify') as notify, \
                patch.object(b.time, 'time', return_value=NOW+1):
            connector.return_value.return_value = Socket()
            with self.assertRaises(asyncio.CancelledError):
                asyncio.run(b.collect(self.pilot))
            self.assertEqual(connector.return_value.call_args.args[0], b.STREAM + '&cursor=1')
            notify.assert_called_once_with(self.pilot, ready=True)
        self.assertEqual(self.state['cursor'], 2)

    def test_systemd_message_contains_only_fixed_status(self):
        b.ingest(self.state, event(1), NOW)
        with patch.dict(os.environ, {'NOTIFY_SOCKET': '/test'}), patch.object(b.socket, 'socket') as sock:
            b.notify(self.pilot, ready=True)
        message = sock.return_value.__enter__.return_value.sendto.call_args.args[0]
        self.assertEqual(message, b'READY=1\nSTATUS=Private pilot started 2026-01-01T00:00:00+00:00 '
                                  b'ends 2026-01-15T00:00:00+00:00 posts=1 days=0/14')
