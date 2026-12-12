"""LunarCrush contract, failure isolation and cache behavior without network I/O."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from test_builder import b, coin


class SocialTests(unittest.TestCase):
    def setUp(self):
        self.now = 1767225600
        self.log = io.StringIO()
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        for context in (patch.object(b, 'LUNAR_KEY', 'synthetic-only'), patch.object(b, 'SOCIAL_REFRESH_SEC', 900),
                        patch.object(b.time, 'time', side_effect=lambda: self.now),
                        patch.object(b, 'utc_now', side_effect=lambda: b.time.strftime('%Y-%m-%dT%H:%M:%SZ', b.time.gmtime(self.now))),
                        contextlib.redirect_stderr(self.log)):
            stack.enter_context(context)

    def test_partial_rows_zero_scores_and_ambiguous_symbols(self):
        rows = [None, {'symbol': 'bad ticker'}, {'symbol': '🚀', 'galaxy_score': 99},
                {'symbol': 'btc', 'galaxy_score': 0, 'sentiment': 100, 'social_dominance': 0},
                {'symbol': 'eth', 'galaxy_score': 150, 'sentiment': 0},
                {'symbol': 'alt', 'galaxy_score': 30}, {'symbol': 'ALT'},
                {'symbol': 'other', 'sentiment': -1, 'galaxy_score': True, 'social_dominance': 101}]
        for key in ('synthetic-only', 'Bearer synthetic-only'):
            with patch.object(b, 'LUNAR_KEY', key), patch.object(b, 'fetch', return_value={'data': rows}) as fetch:
                data, status = b.get_social()
            fetch.assert_called_once_with('https://lunarcrush.com/api4/public/coins/list/v1',
                                          headers={'Authorization': 'Bearer synthetic-only'})
            self.assertTrue(status['ok'])
            self.assertEqual(status['count'], 2)
            self.assertEqual(set(data), {'BTC', 'ETH'})
            self.assertEqual(data['BTC']['galaxy_score'], 0)
            self.assertEqual(data['ETH'], {'sentiment': 0, 'social_source': 'lunarcrush_symbol'})

    def test_disabled_invalid_key_and_empty_results(self):
        for key in ('', 'bad\nheader', 'Bad Value'):
            with patch.object(b, 'LUNAR_KEY', key), patch.object(b, 'fetch') as fetch:
                data, status = b.get_social()
                fetch.assert_not_called()
            self.assertFalse(status['ok'])
            self.assertEqual(status['enabled'], bool(key))
            self.assertFalse(data)
        for payload in ({'data': []}, {'data': [{'symbol': 'btc', 'sentiment': None}]}, {'error': 'do not print'}):
            with patch.object(b, 'fetch', return_value=payload):
                data, status = b.get_social()
            self.assertFalse(status['ok'])
            self.assertIsNone(status['fetched_at'])
            self.assertNotIn('do not print', self.log.getvalue()+json.dumps(status))

    def test_cached_matches_require_the_same_asset_and_unique_symbol(self):
        original = dict(coin(), sentiment=88)
        old = {'coins': [original], 'status': {'lunarcrush': {'ok': True}}}
        self.assertIn('TST', b.previous_social(old, [coin()]))
        self.assertEqual(b.previous_social(old, [coin('other')]), {})
        old['coins'].append(dict(original, id='other'))
        self.assertEqual(b.previous_social(old, [coin()]), {})

    def test_safe_http_error_and_provider_specific_pause(self):
        old = '2025-12-30T00:00:00Z'
        for code, retry, delay in [(401, '5', 3600), (402, None, 21600), (402, '86400', 86400), (403, '5400', 5400),
                                   (429, '7200', 7200), (503, 'invalid', 900)]:
            body = io.BytesIO(b'private')
            failure = HTTPError('https://example.invalid', code, 'private', {'Retry-After': retry}, body)
            with patch.object(b, 'fetch', side_effect=failure) as fetch:
                data, status = b.get_social({'ok': True, 'fetched_at': old})
            fetch.assert_called_once()
            self.assertTrue(body.closed)
            self.assertFalse(data)
            self.assertEqual(status['http_status'], code)
            self.assertEqual(status['fetched_at'], old)
            self.assertEqual(status['last_success_at'], old)
            self.assertEqual(status['attempted_at'], b.utc_now())
            self.assertEqual(b.parse_ts(status['retry_at']), self.now + delay)
            self.assertNotIn('private', self.log.getvalue()+json.dumps(status))
            self.assertNotIn('synthetic-only', self.log.getvalue()+json.dumps(status))
            previous = {'status': {'lunarcrush': status}}
            self.now += delay-1
            self.assertFalse(b.status_due(previous, 'lunarcrush', 900))
            self.assertTrue(b.status_due(previous, 'coingecko_markets', 60))
            self.now += 1
            self.assertTrue(b.status_due(previous, 'lunarcrush', 900))

    def test_failure_drops_scores_keeps_prices_and_recovers_without_early_retry(self):
        error = HTTPError('https://example.invalid', 402, 'subscription', {}, None)
        responses = [{'data': [{'symbol': 'tst', 'sentiment': 58}]}, error,
                     {'data': [{'symbol': 'tst', 'galaxy_score': 71}]}]
        with tempfile.TemporaryDirectory() as tmp, patch.object(b, 'OUT_DIR', tmp), patch.object(b, 'LOGO_DIR', tmp), \
                patch.object(b, 'TOP', 1), patch.object(b, 'LOGO_FETCH_PER_RUN', 0), patch.object(b, 'FRED_KEY', ''), \
                patch.object(b, 'get_markets', return_value=[coin()]), patch.object(b, 'cg', return_value={}), \
                patch.object(b, 'fetch', side_effect=responses) as fetch:
            def cycle(seconds):
                self.now += seconds
                b.build()
                return json.loads((Path(tmp)/'orbit.json').read_text())

            first = cycle(0)
            self.assertEqual(cycle(61)['coins'][0]['sentiment'], 58)
            self.assertEqual(fetch.call_count, 1)
            for snapshot in (cycle(839), cycle(21599)):
                self.assertNotIn('sentiment', snapshot['coins'][0])
                self.assertEqual(snapshot['coins'][0]['current_price'], 1)
                self.assertEqual(snapshot['status']['lunarcrush']['last_success_at'], first['snapshot'])
                self.assertEqual(snapshot['status']['lunarcrush']['http_status'], 402)
                self.assertTrue(snapshot['status']['coingecko_markets']['ok'])
            self.assertEqual(fetch.call_count, 2)
            recovered = cycle(1)
            self.assertTrue(recovered['status']['lunarcrush']['ok'])
            self.assertNotIn('retry_at', recovered['status']['lunarcrush'])
            self.assertEqual(recovered['coins'][0]['galaxy_score'], 71)
            self.assertEqual(fetch.call_count, 3)
