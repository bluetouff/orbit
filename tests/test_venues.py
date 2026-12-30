"""Private, offline controls for the v1 to v2 transition and exchange evidence."""
import datetime as dt
import gzip
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import orbit_slinky as pilot
import orbit_slinky_stats as stats
import orbit_venues as venues
from scripts import deploy_slinky as deploy


NOW = 1770000000
CID = 'bittensor'


def iso(at):
    return dt.datetime.fromtimestamp(at, dt.timezone.utc).isoformat()


def notice(title, body):
    return {'id': 'incident1234', 'created_at': iso(NOW-300), 'status': 'investigating',
            'name': title, 'incident_updates': [{'body': body}]}


def feed(at=NOW, price='100.20'):
    return {'CoinbaseStatus': {'page': {'id': venues.PAGES['Coinbase']}, 'incidents': []},
            'BitstampStatus': {'page': {'id': venues.PAGES['Bitstamp']}, 'incidents': []},
            '/products': [dict(id='TAO-USD', base_currency='TAO', quote_currency='USD',
                               status='online', trading_disabled=False, auction_mode=False,
                               cancel_only=False, post_only=False, limit_only=False)],
            '/api/v2/markets/': [dict(market_symbol='taousd', base_currency='TAO',
                                      counter_currency='USD', trading='Enabled')],
            '/api/v2/currencies/': [dict(currency='TAO', deposit='Enabled', withdrawal='Enabled')],
            'Coinbase': [dict(price=price, time=iso(at-4), size='0.5')],
            'Bitstamp': [dict(price='100.00', date=str(at-1), amount='0.1')]}


def sample(at, price='100.20'):
    rows = ''
    for source, value, stamp in (('coinbase_ws', price, at-4), ('bitstamp_ws', '100.00', at)):
        labels = '{id="TAO/USD",provider="'+source+'"} '
        rows += 'side_car_provider_price'+labels+value+'\nside_car_provider_last_updated_id'+labels+str(stamp)+'\n'
    return pilot.cex(rows, at)


class ReviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db, _ = stats.open_study(self.root/'study.sqlite', NOW)
        self.audit = stats.open_review(self.root/'review.sqlite', NOW)
        self.addCleanup(self.db.close)
        self.addCleanup(self.audit.close)

    def put(self, slot, data=None, price='100.20', market=100, legacy=False, with_sample=True):
        at = NOW+slot*300
        rows = sample(at, price) if with_sample else {}
        quotes = {CID: (at, market, at, 100, 1.5, 2)} if market else {}
        stats.reserve(self.db, slot)
        stats.record(self.db, slot, rows, quotes, at, raw=not legacy)
        if legacy:
            return
        if data is None:
            data = feed(at, price)
        with patch.object(pilot.time, 'time', return_value=at), \
                patch.object(pilot, 'fetch', side_effect=lambda db, v, path: data.get(path, data.get(v))):
            pilot.audit(self.db, self.audit, slot, rows, quotes, NOW+stats.WEEK)
        return stats.publish(self.db, self.root, NOW, at, review=self.audit)['series'][4]

    def test_frozen_coinbase_and_disabled_transfers_preserve_raw(self):
        data = feed(price='107.70')
        data['Coinbase'][0]['time'] = iso(NOW-9*3600)
        data['CoinbaseStatus']['incidents'] = [notice('Disabled Trading & Send/Receives Delayed - Bittensor (TAO)',
            'Trading and staking are disabled and Sends/Receives are delayed for TAO. Fiat deposits remain unaffected.')]
        data['BitstampStatus']['incidents'] = [notice('TAO network', 'Deposits and withdrawals of TAO are temporarily halted.')]
        data['/api/v2/currencies/'][0].update(deposit='Disabled', withdrawal='Disabled')
        s = self.put(0, data, price='107.70')
        self.assertEqual((s['count'], s['verified_count']), (1, 0))
        self.assertEqual(s['history'][0]['bps'], 770)
        self.assertEqual(s['quality']['verdict'], 'blocked')
        sources = s['quality']['venues']
        self.assertEqual(sources['Coinbase']['last'], NOW-9*3600)
        self.assertTrue({'halted', 'transfers', 'stale'} <= set(sources['Coinbase']['flags']))
        self.assertEqual(set(sources['Bitstamp']['flags']), {'transfers', 'deposit', 'withdrawal'})
        self.assertEqual(s['results']['1']['all']['episodes'], 0)
        self.assertNotIn('Delayed', (self.root/'report.json').read_text())
        self.assertEqual(self.db.execute('SELECT first FROM gaps').fetchone()[0], NOW-4)

    def test_true_same_price_is_not_frozen_and_new_timestamps_are_used(self):
        d = feed()
        d['Coinbase'][0]['time'] = iso(NOW-30)
        s = self.put(0, d)
        self.assertEqual(s['verified'][0]['first'], NOW-30)
        self.assertEqual(s['history'][0]['first'], NOW-4)
        self.assertEqual(self.put(1)['verified'][0]['streak'], 2)

    def test_unknown_stale_skew_restrictions_and_unmatched_fail_closed(self):
        for slot, update in enumerate((
            lambda f, t: f.pop('CoinbaseStatus'),
            lambda f, t: f['BitstampStatus'].update(incidents=[{}]),
            lambda f, t: f['Coinbase'][0].update(time=iso(t-65)),
            lambda f, t: f['Coinbase'][0].update(time=iso(t-62)),
            lambda f, t: f['Coinbase'][0].update(time=iso(t-3)),
            lambda f, t: f['Bitstamp'][0].update(date=str(t+1)),
            lambda f, t: f['Coinbase'][0].update(price='100.21'),
            lambda f, t: f['Coinbase'][0].update(price='NaN'),
            lambda f, t: f['/products'][0].update(auction_mode=True),
            lambda f, t: f['/api/v2/markets/'][0].update(trading='Disabled'),
            lambda f, t: f['/api/v2/currencies/'][0].update(deposit='Disabled'),
            lambda f, t: f['CoinbaseStatus'].update(incidents=[notice('Trading suspended', 'All markets')]),
            lambda f, t: f['CoinbaseStatus'].update(incidents=[notice('TAO', 'Monitoring')]),
            lambda f, t: f['Bitstamp'].clear(),
            lambda f, t: f['Coinbase'][0].update(size='0'),
        )):
            at = NOW+slot*300
            d = feed(at)
            update(d, at)
            self.assertFalse(self.put(slot, d)['verified'], slot)
        self.assertEqual(self.put(15)['verified'][0]['baseline'], 0)

    def test_legacy_and_blocked_data_never_influence_rank_or_episodes(self):
        for i in range(13):
            self.put(i, legacy=True)
        for i in range(13, 25):
            s = self.put(i, price='100.01')
        self.assertEqual(s['history'][-1]['verdict'], 'unverified')
        self.assertEqual(s['verified'][0]['baseline'], 11)
        self.put(25)
        d = feed(NOW+26*300)
        d['/products'][0]['trading_disabled'] = True
        self.put(26, d)
        s = self.put(27, price='101')
        self.assertEqual(s['verified'][0]['streak'], 1)
        s = self.put(28, price='102')
        self.assertEqual(s['verified'][0]['baseline'], 14)
        self.assertEqual(s['verified'][0]['qualified'], 1)
        self.assertEqual(s['results']['24']['qualified']['episodes'], 1)
        self.assertEqual(s['count'], 29)
        self.assertEqual((s['verified_count'], s['checked']), (15, 16))
        self.assertFalse(stats.reserve(self.db, 28))
        with self.assertRaises(ValueError):
            stats.open_review(self.root/'review.sqlite', NOW+1)

    def test_incident_missing_status_does_not_close_and_returns_are_forward_only(self):
        d = feed()
        d['BitstampStatus']['incidents'] = [notice('TAO deposits suspended', 'Trading is unaffected.')]
        first = self.put(0, d, with_sample=False)
        self.assertEqual(len(first['incidents']), 1)
        self.assertEqual(first['incidents'][0]['1']['status'], 'pending')
        self.assertIsNone(self.put(1, {})['incidents'][0]['cleared'])
        self.assertEqual(self.put(2)['incidents'][0]['cleared'], NOW+600)
        self.assertEqual(self.put(12, market=103)['incidents'][0]['1']['usd'], 3)
        s = self.put(292)
        self.assertEqual(s['incidents'][0]['24']['status'], 'missing')

    def test_no_partial_rank_on_review_timeout(self):
        with patch.object(venues, 'controls', side_effect=pilot.BudgetExpired), self.assertRaises(pilot.BudgetExpired):
            self.put(0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM gaps').fetchone()[0], 1)
        self.assertEqual(self.put(1)['verified'][0]['baseline'], 0)

    def test_venue_specific_cooldown_bound_and_separate_raw_quota(self):
        with patch.object(pilot.http.client, 'HTTPSConnection') as conn, patch.object(pilot.time, 'time', return_value=NOW):
            response = conn.return_value.getresponse.return_value
            response.status = 429
            response.getheader.return_value = '1800'
            self.assertIsNone(pilot.fetch(self.audit, 'Bitstamp', '/'))
            self.assertIsNone(pilot.fetch(self.audit, 'Bitstamp', '/'))
            self.assertEqual(conn.call_count, 1)
            response.status = 200
            response.getheader.side_effect = lambda field,*_: {'Date':pilot.email.utils.formatdate(NOW, usegmt=True), 'Content-Encoding':'gzip'}.get(field)
            response.read.return_value = gzip.compress(b'[]')
            self.assertEqual(pilot.fetch(self.audit, 'Coinbase', '/'), [])
            response.read.return_value = gzip.compress(b' '*750001+b'[]')
            self.assertIsNone(pilot.fetch(self.audit, 'Coinbase', '/'))
            self.assertFalse(self.db.execute('SELECT * FROM cooldown').fetchall())


class UpgradeTests(unittest.TestCase):
    def test_checked_upgrade_and_rollback(self):
        deadline = dt.datetime.fromtimestamp(NOW+stats.WEEK, dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        status = f'Private study slots=25 comparisons=40 seen CEX/CEX=5/5 CEX/DEX=2/2 ends={deadline}'
        for mode in ('ok', 'changed', 'failure', 'reduced', 'deadline', 'repeated'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temp:
                root = Path(temp).resolve()
                files = {root/'orbit_slinky.py': b'v2\n', root/'orbit_venues.py': b'new\n', root/deploy.UNIT:b'v1\n'}
                for path, data in files.items():
                    if mode == 'repeated':
                        path.write_bytes(data)
                    elif path.name != 'orbit_venues.py':
                        path.write_bytes(b'changed' if mode=='changed' else b'v1\n')
                (root/'slinky').write_bytes(b'trusted')
                state = {'ActiveState':'active','UnitFileState':'enabled','StatusText':status}
                if mode == 'repeated':
                    state['StatusText'] += ' v2 verified=1'
                def systemctl(action, unit):
                    if action == 'start':
                        if not (root/'orbit_venues.py').exists():
                            state['StatusText'] = status
                        elif mode == 'failure':
                            raise ValueError('startup')
                        else:
                            state['StatusText'] = status+' v2 verified=1'
                            if mode == 'reduced':
                                state['StatusText'] = state['StatusText'].replace('=40 ', '=0 ')
                            if mode == 'deadline':
                                state['StatusText'] = state['StatusText'].replace(deadline, iso(NOW)[:19]+'Z')
                with patch.object(deploy, 'INSTALL', root), patch.object(deploy, 'verify_unit'), \
                        patch.object(deploy, 'installed', side_effect=lambda p,n:p.read_bytes()), \
                        patch.object(deploy.front, 'git', return_value='v1'), \
                        patch.object(deploy, 'EXECUTABLES', {deploy.platform.machine():deploy.hashlib.sha256(b'trusted').hexdigest()}), \
                        patch.object(deploy.time,'time',return_value=NOW+100), \
                        patch.object(deploy,'property_value',side_effect=lambda u,k:state[k]), \
                        patch.object(deploy,'systemctl',side_effect=systemctl) as ctl:
                    if mode in ('ok', 'repeated'):
                        deploy.upgrade(files)
                        self.assertEqual((root/'orbit_slinky.py').read_bytes(), b'v2\n')
                        self.assertEqual(ctl.call_count, 0 if mode == 'repeated' else 2)
                    else:
                        with self.assertRaises(ValueError):
                            deploy.upgrade(files)
                        self.assertFalse((root/'orbit_venues.py').exists())
                        if mode != 'changed':
                            self.assertEqual((root/'orbit_slinky.py').read_bytes(), b'v1\n')
                        else:
                            ctl.assert_not_called()
