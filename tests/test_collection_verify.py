import copy
import importlib.util
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

scripts = Path(__file__).parents[1] / 'scripts'
with patch.object(sys, 'path', [str(scripts), *sys.path]):
    spec = importlib.util.spec_from_file_location('collection_verify', scripts / 'verify_collection.py')
    verify = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(verify)

NOW = 1767225600


def snapshot(offset=0):
    stamp = verify.dt.datetime.fromtimestamp(NOW + offset, verify.dt.timezone.utc).isoformat()
    return {'snapshot': stamp, 'status': {key: {'ok': True, 'fetched_at': stamp} for key in ('coingecko_markets',)},
            'coins': [{'asset_type': 'crypto', 'last_updated': stamp, 'id': 'bitcoin'}]}


class VerifyTests(unittest.TestCase):
    def test_spreads_are_validated_and_counted_by_feed_age(self):
        data = snapshot()
        with self.assertRaises(verify.CollectionError):
            verify.spreads_summary(data, NOW)
        sample = dict(at=NOW, low='Kraken', high='Coinbase', quote='USD', bps=5,
                      **{'from': NOW-8, 'to': NOW})
        data['spreads'] = {key: {'bitcoin': dict(checked=NOW, samples=[sample])}
                           for key in ('daily', 'connect')}
        self.assertIn('daily 1/5, Connect 1/5', verify.spreads_summary(data, NOW))
        self.assertIn('daily 1/5, Connect 0/5', verify.spreads_summary(data, NOW+601))
        self.assertIn('daily 0/5, Connect 0/5', verify.spreads_summary(data, NOW+86400))
        sample['quote'] = 'BTC'
        with self.assertRaises(verify.CollectionError):
            verify.spreads_summary(data, NOW)

    def test_daily_context_needs_both_real_dates_and_vote_pairs(self):
        data = snapshot()
        self.assertIn('LIMITED', verify.context_summary(data, NOW))
        stamp = '2026-01-01T00:00:00Z'
        data.update(snapshot=stamp, fear_greed={'value': 12, 'label': 'Extreme Fear', 'observed_at': stamp},
                    votes={cid: {'up': 20, 'down': 80, 'ok': True, 'fetched_at': stamp} for cid in verify.VOTE_IDS})
        data['status'].update(alternative_me={'ok': True}, coingecko_votes={'ok': True})
        self.assertIn('OK', verify.context_summary(data, NOW))
        self.assertIn('LIMITED', verify.context_summary(data, NOW+86400))
        self.assertIn('0/5', verify.context_summary(data, NOW+90001))
        data['votes']['bitcoin']['up'] = -1
        with self.assertRaises(verify.CollectionError):
            verify.context_summary(data, NOW)

    def test_demo_requires_indicators_from_the_current_collection(self):
        data = snapshot()
        data['status']['coingecko_markets']['policy'] = 'demo-250-v1'
        data['coins'].extend(dict(data['coins'][0], id=f'test-{i}') for i in range(19))
        with self.assertRaisesRegex(verify.CollectionError, 'indicators'):
            verify.inspect(data, NOW)
        stamp = data['snapshot']
        data['indicators'] = dict(version=1, asOf=stamp, observed=stamp, sample=stamp, since=stamp,
                                  metrics={'bitcoin': {'days': 0, 'activityDays': 0}}, pairIds=[], pairs=[], journal=[])
        verify.inspect(data, NOW)
        data['indicators']['asOf'] = snapshot(-300)['snapshot']
        with self.assertRaisesRegex(verify.CollectionError, 'indicators'):
            verify.inspect(data, NOW)

    def test_recent_file_cannot_hide_failed_or_old_sources_or_tokens(self):
        verify.inspect(snapshot(), NOW)
        for change in ('failed', 'stale', 'unknown', 'future', 'token', 'old_source'):
            data = snapshot()
            if change == 'failed': data['status']['coingecko_markets']['ok'] = False
            if change == 'stale': data['status']['coingecko_markets']['fetched_at'] = snapshot(-181)['snapshot']
            if change == 'unknown': data['status']['coingecko_markets'].pop('fetched_at')
            if change == 'future': data['status']['coingecko_markets']['fetched_at'] = snapshot(61)['snapshot']
            if change == 'token': data['coins'][0]['asset_type'] = 'xstock'
            if change == 'old_source': data['status']['kraken_xstocks'] = {'ok': True}
            with self.subTest(change=change), self.assertRaises(verify.CollectionError):
                verify.inspect(data, NOW)

    def test_bubble_check_requires_a_playable_hour_after_two_advances(self):
        stamp = snapshot(-300)['snapshot']
        rows = [['bitcoin','btc',1,stamp,None,None], ['ethereum','eth',2,stamp,None,None]]
        for size in (0, 1, 2):
            responses = []
            for n in range(3):
                data = snapshot(n*10)
                frame = {'at':stamp, 'bubbles':rows[:size]}
                report = dict(sequence=n+1, hash=str(n), macro=None, ranks={},
                              observatory=dict(points=[], memory={}, reliability=[]),
                              radar=dict(sectors=[], reports=[], hours=[frame]))
                data['indicators'] = {'research':report}
                responses.append((json.dumps(data).encode(), {}))
            with self.subTest(size=size), patch.object(verify.time, 'time', return_value=NOW+20), \
                    patch.object(verify, 'public', side_effect=responses), \
                    patch.object(verify, 'valid_indicators', return_value=True):
                if size == 2:
                    self.assertEqual(verify.verify(bubbles=True, interval=0), data)
                else:
                    with self.assertRaisesRegex(verify.CollectionError, 'Missing hourly bubble'):
                        verify.verify(bubbles=True, interval=0)

    def test_requires_two_advances_of_each_source_not_just_new_file_dates(self):
        clock = [NOW]
        unchanged = snapshot()
        def sleep(seconds): clock[0] += seconds
        def response(path):
            data = copy.deepcopy(unchanged)
            data['snapshot'] = snapshot(clock[0] - NOW)['snapshot']
            return json.dumps(data).encode(), {}
        with patch.object(verify.time, 'time', side_effect=lambda: clock[0]), patch.object(verify.time, 'monotonic', side_effect=lambda: clock[0]), patch.object(verify.time, 'sleep', side_effect=sleep), patch.object(verify, 'public', side_effect=response):
            with self.assertRaisesRegex(verify.CollectionError, 'Required collection renewals'):
                verify.verify(timeout=60, interval=30)

    def test_two_real_source_advances_pass_and_regressions_fail(self):
        clock = [NOW]
        def sleep(seconds): clock[0] += seconds
        for offsets, fail in [([0, 30, 60], False), ([0, 30, 0], True)]:
            clock[0] = NOW
            responses = [(json.dumps(snapshot(n)).encode(), {}) for n in offsets]
            with patch.object(verify.time, 'time', side_effect=lambda: clock[0]), patch.object(verify.time, 'monotonic', side_effect=lambda: clock[0]), patch.object(verify.time, 'sleep', side_effect=sleep), patch.object(verify, 'public', side_effect=responses):
                if fail:
                    with self.assertRaisesRegex(verify.CollectionError, 'regressed'): verify.verify()
                else: verify.verify()
