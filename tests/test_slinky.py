"""Private study fixtures. No live market, daemon, privilege or deployment access."""
import datetime as dt
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import orbit_slinky as pilot
import orbit_slinky_stats as stats
with patch.object(sys, 'path', [str(Path(__file__).parents[1] / 'scripts'), *sys.path]):
    import deploy_slinky as deploy


NOW = 1770000000


def iso(at):
    return dt.datetime.fromtimestamp(at, dt.timezone.utc).isoformat()


def raw(provider, price, at, symbol='BTC/USD'):
    return (f'side_car_provider_price{{id="{symbol}",provider="{provider}"}} {price}\n'
            f'side_car_provider_last_updated_id{{id="{symbol}",provider="{provider}"}} {at}\n')


def swap(**values):
    return dict(data=[dict(attributes={
        'from_token_address': pilot.USDC, 'to_token_address': pilot.POOLS['ethereum'][1],
        'from_token_amount': '102', 'to_token_amount': '1', 'kind': 'buy',
        'block_timestamp': iso(NOW), 'is_anomalous': False, **values})])


def sample(at, bps=5, other=False):
    a, b = ('Bitstamp', 'Coinbase') if not other else ('Coinbase', 'Bitstamp')
    return {'at': at, 'from': at-3, 'to': at-1, 'low': a, 'high': b, 'quote': 'USD', 'bps': bps}


def snapshot():
    coins = [{'id': cid, 'last_updated': iso(NOW), 'current_price': 20, 'total_volume': 10+i,
              'market_cap': 1000, stats.CHANGE: i} for i, cid in enumerate(
                  [*pilot.spreads.ASSETS, *('coin-'+str(i) for i in range(20))])]
    coins[1]['total_volume'] = 1000
    return {'status': {'coingecko_markets': {'ok': True, 'fetched_at': iso(NOW)}}, 'coins': coins}


class InputTests(unittest.TestCase):
    def test_cex_direct_pairs_only(self):
        self.assertEqual(len(pilot.markets()['markets']), 5)
        first = raw('coinbase_ws', 100, NOW-60)
        second = raw('bitstamp_ws', 101, NOW)
        self.assertEqual(pilot.cex(first+second, NOW)['bitcoin']['bps'], 100)
        for bad in [raw('coinbase_ws', 110, NOW), raw('bitstamp_ws', 102, NOW, 'BTC/USDC'),
                    raw('bitstamp_ws', 101, NOW+1), raw('bitstamp_ws', 'NaN', NOW),
                    raw('bitstamp_ws', 101, NOW-121), raw('bitstamp_ws', 101, NOW-301),
                    raw('kraken_ws', 105, NOW), second+second]:
            self.assertFalse(pilot.cex(first+bad, NOW))

    def test_dex_contracts_side_and_time(self):
        trade = pilot.swap(swap(), 'ethereum', NOW)
        self.assertEqual(trade, ('USDC', 'Uniswap V4', 102, NOW))
        sale = swap(kind='sell', from_token_address=pilot.POOLS['ethereum'][1],
                    to_token_address=pilot.USDC, from_token_amount='1', to_token_amount='102')
        self.assertEqual(pilot.swap(sale, 'ethereum', NOW), trade)
        self.assertIsNone(pilot.swap(sale, 'chainlink', NOW))
        for bad in [swap(kind='sell'), swap(is_anomalous=True), swap(to_token_amount='inf'),
                    swap(from_token_amount='99'), swap(from_token_address='USD'), swap(to_token_address='WETH'),
                    swap(block_timestamp=iso(NOW-301)), swap(block_timestamp=iso(NOW+1)),
                    swap(block_timestamp='2026-01-01'), {'data': [None]}, {}, None]:
            self.assertIsNone(pilot.swap(bad, 'ethereum', NOW))
        rows = [dict(price='101', time=NOW*1000-59999), dict(price='100', time=NOW*1000-5)]
        self.assertEqual(pilot.cross('ethereum', trade, rows, NOW)['bps'], 200)
        for ms in (NOW*1000-60001, NOW*1000+1, NOW, True):
            self.assertIsNone(pilot.cross('ethereum', trade, [dict(price='100', time=ms)], NOW))

    def test_quotes_require_fresh_status_and_paired_observations(self):
        data = snapshot()
        ctx = stats.context(data, NOW)
        self.assertGreater(ctx['ethereum'][-2], 1)
        self.assertAlmostEqual(ctx['ethereum'][-1], 1)
        self.assertIsNone(ctx['bitcoin'][-1])
        self.assertFalse(stats.context(data, NOW+421))
        data['coins'][0][stats.CHANGE] = -100
        self.assertIsNone(stats.context(data, NOW)['ethereum'][-1])
        data['coins'][1]['last_updated'] = iso(NOW-61)
        self.assertNotIn('ethereum', stats.context(data, NOW))
        data['coins'][0]['last_updated'] = iso(NOW+1)
        self.assertFalse(stats.context(data, NOW))
        data = snapshot()
        data['coins'] = data['coins'][:10]
        self.assertIsNone(stats.context(data, NOW)['ethereum'][-2])
        data['coins'].append(data['coins'][0])
        self.assertFalse(stats.context(data, NOW))

    def test_bad_snapshot_no_symlinks(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)/'snapshot'
            path.write_text('[]')
            self.assertFalse(pilot.context(path))
            path.write_text(json.dumps(snapshot()))
            link = path.with_suffix('.link')
            link.symlink_to(path)
            with patch.object(pilot.time, 'time', return_value=NOW):
                self.assertTrue(pilot.context(path))
                self.assertFalse(pilot.context(link))


class StudyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root/'study.sqlite'
        self.db, _ = stats.open_study(self.path, NOW)
        self.addCleanup(self.db.close)

    def put(self, slot, bps=5, reverse=False, price=100, btc=50, z=1.2, rel=.6, age=0):
        at = NOW+slot*300
        self.assertTrue(stats.reserve(self.db, slot))
        quotes = {'ethereum': (at-age, price, at-age, btc, z, rel)} if price else {}
        stats.record(self.db, slot, {'ethereum': sample(at, bps, reverse)}, quotes, at)
        return self.db.execute('SELECT * FROM gaps WHERE slot=?', (slot,)).fetchone()

    def onset(self):
        for slot in range(12):
            self.put(slot)
        self.assertFalse(self.put(12, 12)['unusual'])
        return self.put(13, 20)

    def test_restart_expiry_and_no_replay(self):
        self.assertTrue(stats.reserve(self.db, 0))
        self.assertFalse(stats.reserve(self.db, 0))
        self.assertFalse(stats.reserve(self.db, 2016))
        with patch.object(pilot, 'STATE', self.root), patch.object(pilot.time, 'time', return_value=NOW+stats.WEEK), \
                patch.object(pilot, 'burst') as burst, patch.object(pilot, 'notify'):
            pilot.run()
            burst.assert_not_called()
        report = json.loads((self.root/'report.json').read_text())
        self.assertEqual(report['start'], NOW)
        self.assertEqual(report['expected'], 2016)
        self.assertTrue(report['finished'])
        self.assertEqual((self.root/'report.json').stat().st_mode & 0o777, 0o600)
        self.assertNotIn('price":', json.dumps(report).replace('missing_price', 'missing'))

    def test_private_sampling_cycle_stops_and_never_uses_public_export(self):
        with patch.object(pilot, 'STATE', self.root), patch.object(pilot.time, 'time', return_value=NOW), \
                patch.object(pilot, 'burst', return_value={'ethereum': sample(NOW)}) as burst, \
                patch.object(pilot, 'dex', return_value=None), patch.object(pilot, 'context', return_value={}), \
                patch.object(pilot, 'notify'), patch.object(pilot.signal, 'signal'), patch.object(pilot.signal, 'alarm'), \
                patch.object(pilot, 'fetch', return_value=None), patch.object(pilot.spreads, 'collect_connect') as export:
            def finish(_):
                pilot.time.time.return_value = NOW+stats.WEEK
            with patch.object(pilot.time, 'sleep', side_effect=finish):
                pilot.run()
            burst.assert_called_once()
            export.assert_not_called()
        report = json.loads((self.root/'report.json').read_text())
        self.assertEqual(report['series'][1]['count'], 1)
        self.assertEqual(report['series'][5]['count'], 0)

    def test_rank_streak_and_qualification(self):
        event = self.onset()
        self.assertEqual((event['percentile'],event['episode'],event['qualified']), (100,1,1))
        self.assertEqual(self.put(14, 30)['episode'], 0)
        self.assertEqual(self.put(15, 31, reverse=True)['streak'], 1)
        self.assertEqual(self.put(17, 33)['streak'], 1)
        self.assertFalse(self.put(18, 35, rel=.49)['qualified'])
        self.assertFalse(self.put(19, 40, z=.99)['qualified'])
        self.assertFalse(self.put(20, 45, price=None)['qualified'])
        self.assertIsNone(self.put(320, 100)['percentile'])

    def test_duplicate_updates_and_wrong_quote_do_not_enter_baseline(self):
        self.put(0)
        self.assertTrue(stats.reserve(self.db, 1))
        stats.record(self.db, 1, {'ethereum': sample(NOW)}, {}, NOW+300)
        self.assertEqual(self.db.execute('SELECT count(*) FROM gaps').fetchone()[0], 1)
        self.assertTrue(stats.reserve(self.db, 2))
        with self.assertRaises(ValueError):
            stats.record(self.db, 2, {'dex:ethereum': sample(NOW+600)}, {}, NOW+600)

    def test_future_only_outcomes_and_missing_horizons(self):
        event = self.onset()
        def totals(now, hours=1):
            return stats.outcomes(self.db, 'ethereum', hours, now, NOW+stats.WEEK)['qualified']
        at = event['at']
        self.assertEqual(totals(at)['pending'], 1)
        self.put(25, 4, price=500, age=1)
        self.put(26, 6, price=110, btc=52)
        result = totals(at+3900)
        self.assertEqual(result['usd'], {'n':1, 'median':10})
        self.assertAlmostEqual(result['vs_btc']['median'], (1.1/1.04-1)*100, places=5)
        self.assertEqual(result['change_bps']['median'], -14)
        later = totals(at+stats.DAY+601, 24)
        self.assertEqual(later['missing_gap'], 1)
        self.assertEqual(later['missing_price'], 1)
        self.assertIsNone(later['usd']['median'])
        cut = stats.outcomes(self.db, 'ethereum', 24, at+60, at+60)['all']
        self.assertEqual(cut['censored'], 1)

    def test_quota_persists_without_more_requests(self):
        with patch.object(pilot.http.client, 'HTTPSConnection') as conn, patch.object(pilot.time, 'time', return_value=NOW):
            response = conn.return_value.getresponse.return_value
            response.status = 429
            response.getheader.return_value = '1800'
            self.assertIsNone(pilot.dex(self.db, 0))
            db, start = stats.open_study(self.path, NOW+10)
            self.addCleanup(db.close)
            self.assertEqual(start, NOW)
            self.assertIsNone(pilot.dex(db, 1))
            self.assertEqual(conn.call_count, 1)
            self.assertEqual(db.execute('SELECT until_at FROM cooldown').fetchone()[0], NOW+1800)
            self.assertEqual(pilot.retry_at(429, '1', NOW), NOW+900)


class InstallTests(unittest.TestCase):
    def test_digest_before_extraction_and_no_symlink(self):
        with patch.object(deploy, 'archive', return_value=('test','a'*64)), patch.object(tarfile, 'open') as op:
            with self.assertRaises(ValueError):
                deploy.binary(b'invalid')
            op.assert_not_called()
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode='w:gz') as package:
            info = tarfile.TarInfo('test/slinky')
            info.type = tarfile.SYMTYPE
            info.linkname = '../other'
            package.addfile(info)
        raw = buf.getvalue()
        with patch.object(deploy, 'archive', return_value=('test', hashlib.sha256(raw).hexdigest())):
            with self.assertRaises(ValueError):
                deploy.binary(raw)

    def test_revision_and_unit_scope(self):
        rev = 'a'*40
        for calls in (['b'*40], [rev, ' M file']):
            with patch.object(deploy.front, 'git', side_effect=calls), self.assertRaises(ValueError):
                deploy.plan(rev)
        unit = (deploy.front.REPO/'deploy'/deploy.UNIT).read_text()
        for value in ('MemoryMax=192M', 'CPUQuota=20%', 'StateDirectoryMode=0700', 'UMask=0077',
                      'ProtectSystem=strict', 'DynamicUser=yes', 'NoNewPrivileges=yes'):
            self.assertIn(value, unit)
        self.assertNotIn('EnvironmentFile', unit)
        self.assertFalse(any('slinky' in p.name for p in (deploy.front.REPO/'web').rglob('*')))

    def test_only_the_private_unit_is_started_and_invalid_status_stops_it(self):
        report = {'series': [{'key': 'ethereum', 'count': 2}, {'key': 'dex:ethereum', 'count': 1}],
                  'end': NOW+stats.WEEK, 'slots': 2}
        status = pilot.status_line(report)
        self.assertIn('comparisons=3 seen CEX/CEX=1/5 CEX/DEX=1/2', status)
        for valid in (True, False):
            with tempfile.TemporaryDirectory() as d:
                root = Path(d).resolve()
                unit = root/deploy.UNIT
                props = dict(ActiveState='inactive', UnitFileState='disabled',
                             StatusText=status if valid else 'unexpected')
                def systemctl(action, *args):
                    if action == 'start':
                        props['ActiveState'] = 'active'
                    return ''
                with patch.object(deploy, 'INSTALL', root/'service'), patch.object(deploy, 'UNIT_DIR', root), \
                        patch.object(deploy, 'trusted'), patch.object(deploy, 'verify_unit'), \
                        patch.object(deploy, 'property_value', side_effect=lambda u,k: props[k]), \
                        patch.object(deploy, 'systemctl', side_effect=systemctl) as ctl:
                    if valid:
                        deploy.install({unit:b'test'}, b'fixture')
                        self.assertEqual((root/'service'/'slinky').stat().st_mode & 0o777, 0o755)
                    else:
                        with self.assertRaises(ValueError):
                            deploy.install({unit:b'test'}, b'fixture')
                    calls = [c.args for c in ctl.call_args_list if c.args[0] in ('start','stop','enable','disable')]
                    expected = ['start','enable'] if valid else ['start','stop','disable']
                    self.assertEqual(calls, [(action,deploy.UNIT) for action in expected])

    def test_dropins_block_activation(self):
        props = dict(FragmentPath=str(deploy.UNIT_DIR/deploy.UNIT), DropInPaths='override.conf')
        with patch.object(deploy, 'property_value', side_effect=lambda u,k: props[k]), self.assertRaises(ValueError):
            deploy.verify_unit()
