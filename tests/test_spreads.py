import datetime as dt
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import orbit_spreads as s

NOW = 1767225600 + 500


def ticker(venue='binance', price=100, age=10, **extra):
    stamp = dt.datetime.fromtimestamp(NOW-age, dt.timezone.utc).isoformat()
    return {**dict(coin_id='bitcoin', base='BTC', target='USDT', target_coin_id='tether',
                   is_anomaly=False, is_stale=False, market={'identifier': venue},
                   last=price, last_traded_at=stamp), **extra}


def metrics(provider, price, when=NOW-1, symbol='BTCUSDT'):
    return (f'side_car_provider_price{{decimals="8",id="btc/usdt",provider="{provider}"}} {price}\n'
            f'side_car_provider_last_updated_id{{id="{symbol}",provider="{provider}",provider_type="api"}} {when}\n')


class SpreadTests(unittest.TestCase):
    def daily(self, *rows):
        data = s.init({}, NOW)
        payload = dict(id='bitcoin', tickers=list(rows))
        s.observe(data['daily'], 'bitcoin', s.tickers('bitcoin', payload), NOW, True)
        self.assertTrue(s.valid(data, NOW))
        return data['daily']['bitcoin']['samples']

    def test_prefers_cross_type_with_resolved_ids_and_preserves_times(self):
        rows = self.daily(ticker(), ticker('kraken', 102), ticker('uniswap_v3', 101, 70, base='address', target='contract'))
        self.assertEqual(rows, [dict(low='Binance', high='Uniswap V3', bps=100, quote='USDT',
                                     at=NOW, **{'from': NOW-70, 'to': NOW-10})])
        self.assertEqual(self.daily(ticker(), ticker('kraken', 102))[0]['bps'], 200)

    def test_ignores_incompatible_and_untrusted_ticks(self):
        self.assertEqual(self.daily(ticker(), ticker('kraken', 99, 71), ticker('gdax', 101, -1),
                                    ticker('kraken', 101, 301), ticker('gdax', 100, is_stale=True),
                                    ticker('kraken', 101, coin_id='wrapped-bitcoin'),
                                    ticker('gdax', 100, is_anomaly=True), ticker('kraken', True),
                                    ticker('gdax', 100, target='USD', target_coin_id=None),
                                    ticker('uniswap_v3', 101, target_coin_id='usd-coin'),
                                    ticker('kraken', 200, last_traded_at='2026-01-01T00:08:19'),
                                    ticker('gdax', float('nan')), ticker('kraken', 0), ticker('<script>'),
                                    ticker('gdax', 99, market=[]), ticker('gdax', 101, base='WBTC'), {}), [])
        self.assertEqual(self.daily(ticker(), ticker('kraken', 98), ticker('kraken', 99)), [])
        self.assertFalse(list(s.tickers('bitcoin', dict(id='ethereum', tickers=[ticker()]))))

    def test_budget_and_history_limit_and_failure(self):
        data = s.init({}, NOW)
        for i in range(34):
            now = NOW+i*s.DAY
            quotes = [('USD', 'Kraken', 98, now-1), ('USD', 'Coinbase', 99, now-1)]
            s.observe(data['daily'], 'bitcoin', quotes, now, True)
            s.observe(data['daily'], 'bitcoin', [], now+1, True)
        self.assertTrue(s.valid(data, now))
        self.assertEqual(len(data['daily']['bitcoin']['samples']), 31)
        snapshot = s.init({'spreads': data}, now)
        s.observe(snapshot['daily'], 'bitcoin', [], now+s.DAY, True)
        self.assertEqual(snapshot['daily']['bitcoin']['checked'], now+s.DAY)
        self.assertEqual(data['daily']['bitcoin']['checked'], now)
        for key, bad in [('low', 'arbitrary'), ('to', now+5), ('bps', True), ('quote', 'RUR'),
                         ('payload', 'unexpected'), ('at', now-2)]:
            copy = s.init({'spreads': data}, now)
            last = copy['daily']['bitcoin']['samples']
            last[-1] = {**last[-1], key: bad}
            self.assertFalse(s.valid(copy, now), key)
            self.assertEqual(s.init({'spreads': copy}, now), s.init({}, now))

    def test_local_export_rejects_ambiguous_pairs_and_duplicate_metrics(self):
        self.assertEqual(list(s.metrics(metrics('unknown', 1))), [])
        self.assertEqual(list(s.metrics(metrics('binance_api', 1, symbol='BTCUSD'))), [])
        self.assertEqual(list(s.metrics(metrics('binance_api', 1)*2)), [])
        self.assertEqual(list(s.metrics(metrics('kraken_api', 1).splitlines()[0])), [])
        self.assertEqual(list(s.metrics(metrics('kraken_api', 1, symbol='btc-usdt'))),
                         [('BTC', ('USDT', 'Kraken', 1, NOW-1))])

    def test_connect_export_is_optional_fresh_bounded_and_not_a_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'in.prom'
            data = {}
            with patch.object(s, 'METRICS', str(path)):
                s.collect_connect(data, NOW)
                self.assertEqual(data, {})
                path.write_text(metrics('binance_api', 100)+metrics('osmosis_api', 101))
                os.utime(path, (NOW, NOW))
                s.collect_connect(data, NOW)
                self.assertEqual(data['bitcoin']['samples'][0]['high'], 'Osmosis')
                self.assertTrue(s.valid({'connect': data, 'daily': {}}, NOW))
                s.collect_connect(data, NOW+100)
                self.assertEqual(data['bitcoin']['checked'], NOW)
                s.collect_connect(data, NOW+301)
                self.assertEqual(data['bitcoin']['checked'], NOW+301)
                self.assertEqual(len(data['bitcoin']['samples']), 1)
                path.rename(Path(tmp)/'other')
                path.symlink_to(Path(tmp)/'other')
                blocked = {}
                s.collect_connect(blocked, NOW)
                self.assertFalse(blocked['bitcoin']['samples'])
