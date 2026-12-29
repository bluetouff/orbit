"""Offline, synthetic daily context fixtures."""
import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

from test_builder import b, coin, v


NOW = 1767225600


def index_row(days=0, score=20):
    return {'timestamp': str(NOW - days * 86400), 'value': str(score), 'value_classification': 'Fear'}


def pair(cid='bitcoin', up=20, down=80):
    return dict(id=cid, sentiment_votes_up_percentage=up, sentiment_votes_down_percentage=down)


class ContextTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = NOW + 100
        def stamp():
            return dt.datetime.fromtimestamp(self.now, dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        for ctx in (patch.object(b.time, 'time', side_effect=lambda: self.now), patch.object(b, 'utc_now', side_effect=stamp),
                    patch.object(b, 'OUT_DIR', tmp.name), patch.object(b, 'LOGO_DIR', tmp.name),
                    patch.object(b.time, 'sleep'), patch.object(b, '_CG_LAST_REQUEST', None),
                    patch.object(b, 'CG_TIER', 'demo'), patch.object(b, 'CG_KEY', 'synthetic-only'),
                    patch.object(b, 'TOP', 250), patch.object(b, 'MARKETS_REFRESH_SEC', 300),
                    patch.object(b, 'GLOBAL_REFRESH_SEC', 3600)):
            ctx.start()
            self.addCleanup(ctx.stop)

    def test_cold_start_five_ticks_preserve_market_observations_and_prior_context(self):
        def request(url, headers=None):
            if 'alternative.me/' in url:
                return {'data': [index_row(7, 10), index_row()]}
            if '/coins/markets?' in url:
                return [dict(coin('bitcoin' if i == 0 else f'test-{i}'), last_updated=b.utc_now()) for i in range(20)]
            if '/global?' in url:
                return {'data': {'total_market_cap': {'usd': 2000}}}
            return pair(url.split('?')[0].split('/')[-1])

        snapshots = []
        publish = b.publish_snapshot
        def capture(data):
            publish(data)
            snapshots.append(json.loads((self.root/'orbit.json').read_text()))
        with patch.object(b, 'fetch', side_effect=request) as fetch, patch.object(b, 'publish_snapshot', side_effect=capture), \
                patch.object(b, 'PROFILE', 'demo-250-v1'), patch.object(b, 'FRED_KEY', ''), patch.object(b, 'LOGO_FETCH_PER_RUN', 0):
            for _ in range(5):
                b.build()
                self.now += 35
            self.assertEqual(fetch.call_count, 8)
            self.assertEqual(len(snapshots[-1]['votes']), 5)
            self.assertEqual(snapshots[-1]['fear_greed']['change_7d'], 10)
            self.assertEqual(snapshots[0]['status']['coingecko_markets']['fetched_at'],
                             snapshots[-1]['status']['coingecko_markets']['fetched_at'])
            self.now += 131
            b.build()
            self.assertEqual(fetch.call_count, 9)
        self.assertEqual(snapshots[-2]['votes'], snapshots[-3]['votes'])
        self.assertEqual(len(snapshots[-2]['spreads']['daily']), 5)
        self.assertEqual(snapshots[-2]['spreads'], snapshots[-3]['spreads'])
        self.assertEqual(snapshots[-2]['fear_greed'], snapshots[-3]['fear_greed'])
        self.assertTrue(all(v.valid_context(snapshot) for snapshot in snapshots))
        self.assertEqual(v.main(self.root/'orbit.json'), 0)

    def test_calendar_changes_and_boundaries(self):
        result = b.fear_index({'data': [index_row(7, 100), index_row(0, 0), index_row(29, 0)]}, NOW)
        self.assertEqual(result['change_7d'], -100)
        self.assertIsNone(result['change_30d'])
        self.assertEqual(result['observed_at'], '2026-01-01T00:00:00Z')
        self.assertEqual(b.fear_index({'data': [index_row(), index_row(30, 5)]}, NOW)['change_30d'], 15)
        for payload in [None, [], {}, {'metadata': {'error': 'failure'}, 'data': [index_row()]},
                        *({'data': rows} for rows in ([None], [index_row(1)], [index_row(-1)], [index_row(), index_row()],
                         [index_row(0, 101)], [index_row(0, True)], [dict(index_row(), value_classification='<b>')]))]:
            with self.assertRaises(ValueError):
                b.fear_index(payload, NOW)

    def test_vote_identity_both_sides_and_true_zero(self):
        self.assertEqual(b.vote_pair('bitcoin', pair(up=0, down=100)), {'up': 0, 'down': 100})
        for payload in (None, {}, pair('wrapped-bitcoin'), pair(up=None), pair(up='20'), pair(up=True, down=99),
                        pair(up=-1, down=101), pair(up=0, down=0), pair(up=float('nan')), pair(up=40)):
            with self.assertRaises(ValueError):
                b.vote_pair('bitcoin', payload)

    def test_staggered_daily_requests_preserve_times_and_key_boundary(self):
        snapshot = {}
        def request(url, headers=None):
            if url.startswith('https://api.alternative.me/'):
                self.assertIsNone(headers)
                return {'data': [index_row()]}
            self.assertEqual(set(headers), {'x-cg-demo-api-key'})
            self.assertIn('market_data=false', url)
            self.assertIn('tickers=true', url)
            return pair(url.split('?')[0].split('/')[-1])
        with patch.object(b, 'fetch', side_effect=request) as fetch:
            for n in range(7):
                data, status = b.get_context(snapshot, True)
                snapshot = {**data, 'snapshot': b.utc_now(), 'status': status}
                self.assertTrue(v.valid_context(snapshot))
                self.assertEqual(len(data['votes']), min(n+1, 5))
                self.now += 35
            self.assertEqual(fetch.call_count, 6)
        self.assertEqual(tuple(data['votes']), b.VOTE_IDS)
        self.assertFalse(status['coingecko_votes']['partial'])
        self.assertNotEqual(data['votes']['bitcoin']['fetched_at'], data['votes']['ethereum']['fetched_at'])
        self.assertEqual(json.loads((self.root/'.coingecko-budget.json').read_text())['calls'], 5)
        self.assertNotIn('synthetic-only', json.dumps(snapshot))
        data['votes']['bitcoin']['up'] = 90
        self.assertFalse(v.valid_context(snapshot))
        data['votes'].clear()
        data['fear_greed']['change_7d'] = 30
        self.assertFalse(v.valid_context(snapshot))

    def test_invalid_fresh_response_withdraws_old_numbers_and_defers_retries(self):
        with patch.object(b, 'fetch', side_effect=[{'data': [index_row()]}, pair()]):
            data, status = b.get_context({}, True)
        stamp = b.utc_now()
        self.now += b.DAY
        with patch.object(b, 'fetch', side_effect=[{'data': [index_row()]}, pair(up=None), pair('ethereum')]) as fetch:
            data, status = b.get_context({**data, 'status': status}, True)
            self.assertIsNone(data['fear_greed'])
            self.assertFalse(status['alternative_me']['ok'])
            self.assertEqual(status['alternative_me']['last_success_at'], stamp)
            self.assertNotIn('up', data['votes']['bitcoin'])
            self.assertFalse(data['votes']['bitcoin']['ok'])
            data, status = b.get_context({**data, 'status': status}, True)
            self.assertEqual(fetch.call_count, 3)
            self.assertTrue(data['votes']['ethereum']['ok'])
            self.assertEqual(status['coingecko_votes']['covered'], 1)
        self.now += 3601
        with patch.object(b, 'fetch', return_value={'data': [index_row(-1)]}) as fetch:
            data, status = b.get_context({**data, 'status': status}, False)
            self.assertTrue(status['alternative_me']['ok'])
            fetch.assert_called_once()

    def test_reserve_stops_votes_before_market_calls(self):
        ledger = self.root/'.coingecko-budget.json'
        ledger.write_text(json.dumps({'month': '2026-01', 'calls': 232}))
        with patch.object(b, 'fetch', return_value={'data': [index_row()]}) as request:
            data, status = b.get_context({}, True)
            self.assertEqual(status['coingecko_votes']['error'], 'VoteBudgetReserved')
            self.assertFalse(data['votes'])
            b.get_context({**data, 'status': status}, True)
            request.assert_called_once()
            self.assertEqual(json.loads(ledger.read_text())['calls'], 232)
            b.cg('coins/markets', {})
            self.assertEqual(json.loads(ledger.read_text())['calls'], 233)

    def test_cooldown_shared_and_no_raw_provider_errors(self):
        error = urllib.error.HTTPError('https://example.invalid', 429, 'private-body', {'Retry-After': '500'}, None)
        with patch.object(b, 'fetch', side_effect=[{'data': [index_row()]}, error]) as request:
            data, status = b.get_context({}, True)
            self.assertIn('retry_at', status['coingecko_votes'])
            self.assertNotIn('private-body', json.dumps(status))
            b.get_context({**data, 'status': status}, True)
            with self.assertRaises(b.CoinGeckoCooldown):
                b.cg('coins/markets', {})
            self.assertEqual(data['votes']['bitcoin']['http_status'], 429)
            self.now += 600
            b.get_context({**data, 'status': status}, True)
            self.assertEqual(request.call_count, 2)
            self.assertLess(b.read_rate_limit()['retry_at'], self.now)

    def test_legacy_fields_do_not_survive_market_failure(self):
        previous = {'coins': [dict(coin(), retired_score=98)], 'status': {'retired_feed': {'ok': True}}}
        with patch.object(b, 'load_previous', return_value=previous), patch.object(b, 'get_markets', side_effect=OSError), \
                patch.object(b, 'fetch', side_effect=OSError), patch.object(b, 'FRED_KEY', ''):
            b.build()
        data = (self.root/'orbit.json').read_text()
        self.assertNotIn('retired', data)
        self.assertFalse(json.loads(data)['status']['coingecko_markets']['ok'])
