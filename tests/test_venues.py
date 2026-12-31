"""Private, offline controls for the private pilot upgrades and exchange evidence."""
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
from scripts import deploy_slinky as deploy, slinky_report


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


class ReviewFixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db, _ = stats.open_study(self.root/'study.sqlite', NOW)
        self.audit = stats.open_review(self.root/'review.sqlite', NOW)
        self.addCleanup(self.db.close)
        self.addCleanup(self.audit.close)

    def put(self, slot, data=None, price='100.20', market=100, legacy=False, with_sample=True, seen=None):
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
            pilot.audit(self.db, self.audit, slot, rows, quotes, NOW+stats.WEEK, seen)
        return stats.publish(self.db, self.root, NOW, at, review=self.audit)['series'][4]

    def restricted(self, slot, price='100.20', *, halted=False):
        d = feed(NOW+slot*300, price)
        d['/api/v2/currencies/'][0]['withdrawal'] = 'Disabled'
        d['/products'][0]['trading_disabled'] = halted
        return self.put(slot, d, price=price)


class ReviewTests(ReviewFixture):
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


    def test_chronological_partial_reopen_supersedes_title(self):
        alert = notice('Disabled trading & delayed transfers (TAO)', '')
        alert['status'] = 'monitoring'
        alert['incident_updates'] = [
            dict(created_at=iso(NOW-30), body='Sends and receives for TAO have been re-enabled.'),
            dict(created_at=iso(NOW-200), body='Trading disabled for TAO. Deposits suspended.'),
            dict(created_at=iso(NOW-85), body='Trading and staking for TAO have been re-enabled. Sends remain disabled.')]
        d = feed()
        d['CoinbaseStatus']['incidents'] = [alert]
        d['/products'][0]['limit_only'] = True
        d['/api/v2/currencies/'][0]['deposit'] = 'Disabled'
        s = self.put(0, d)
        a = s['quality']['venues']['Coinbase']
        self.assertNotIn('halted', a['flags'])
        self.assertNotIn('transfers', a['flags'])
        self.assertIn('monitoring', a['flags'])
        self.assertEqual(s['quality']['verdict'], 'fragmented')
        self.assertEqual((a['market'], a['mode']), ('restricted', 'limit_only'))
        self.assertEqual(s['reopenings'][0]['announced'], NOW-85)
        self.assertEqual(s['reopenings'][0]['status'], 'pending')
        self.assertFalse(s['verified'])
        alert['incident_updates'].pop(0)
        flags, resumed = venues.notice_state(alert['name'], alert['incident_updates'], NOW-300, NOW)
        self.assertEqual(flags, ['transfers'])
        self.assertEqual(resumed, NOW-85)
        alert['incident_updates'].append(dict(created_at=iso(NOW+1), body='Trading resumed.'))
        self.assertIsNone(venues.notices(d['CoinbaseStatus'], 'Coinbase', NOW))

    def test_announcement_cannot_override_exchange_or_create_a_trade(self):
        d = feed()
        d['CoinbaseStatus']['incidents'] = [notice('TAO trading halted', 'Trading resumed.')]
        d['/products'][0]['trading_disabled'] = True
        s = self.put(0, d)
        self.assertEqual(s['quality']['venues']['Coinbase']['market'], 'halted')
        self.assertFalse(s['reopenings'])
        d['/products'][0]['trading_disabled'] = False
        d['Coinbase'][0]['time'] = iso(NOW-350)
        self.assertFalse(self.put(1, d)['reopenings'])
        self.assertEqual(venues.notice_state('Trading suspended', [dict(body='Trading has not resumed.')],
                                              NOW-1, NOW), (['halted'], None))
        self.assertEqual(venues.notice_state('Trading suspended', [dict(body='Trading will resume soon.')],
                                              NOW-1, NOW), (['halted'], None))

    def test_transitions_reopening_recovery_and_missed_slot(self):
        d = feed()
        d['/products'][0]['trading_disabled'] = True
        self.put(0, d)
        self.assertFalse(self.put(1, {})['reopenings'])
        self.assertFalse(self.put(2, with_sample=False)['reopenings'])
        d = feed(NOW+900)
        d['/products'][0]['limit_only'] = True
        s = self.put(3, d)
        self.assertEqual(s['quality']['verdict'], 'fragmented')
        self.assertEqual(s['fragmentation']['current']['bps'], 20)
        self.assertEqual(s['verified_count'], 0)
        self.assertEqual(s['reopenings'][0]['detected'], NOW+900)
        s = self.put(4, price='100.01')
        self.assertEqual(s['verified'][0]['baseline'], 0)
        self.assertIsNone(s['fragmentation']['current'])
        self.assertEqual([x['market'] for x in s['transitions'] if x['venue']=='Coinbase'],
                         ['operational', 'restricted', 'operational', 'unknown', 'halted'])
        self.assertIsNone(self.put(6, price='100.01')['reopenings'][0]['seconds'])
        self.put(7, price='100.10')
        self.assertIsNone(self.put(8, price='100.01')['reopenings'][0]['seconds'])
        s = self.put(9, price='100.02')
        self.assertEqual(s['reopenings'][0]['seconds'], 1800)
        self.assertEqual(s['reopenings'][0]['status'], 'normalized')
        self.assertEqual(len(s['reopenings']), 1)
        self.assertEqual(s['fragmentation']['count'], 1)
        self.assertEqual(s['results']['1']['all']['episodes'], 0)

    def test_summary_does_not_treat_missing_as_healthy(self):
        d = feed()
        d['Coinbase'][0].update(price='99')
        self.put(0, d)
        self.put(1, with_sample=False)
        r = json.loads((self.root/'report.json').read_text())
        text = slinky_report.summary(r)
        self.assertIn('prix absent des transactions ×1', text)
        self.assertIn('sans relevé', text)
        self.assertNotIn('transaction non vérifiée', text)
        self.assertIn('contrôle non lancé, aucune paire Slinky comparable', text)
        self.assertNotIn('None', text)
        r['series'][4]['rejections'][0]['reason'] = 'untrusted'
        with self.assertRaises(KeyError):
            slinky_report.summary(r)

    def test_new_halt_interrupts_recovery_and_study_censors_pending(self):
        d = feed()
        d['/api/v2/markets/'][0]['trading'] = 'Disabled'
        self.put(0, d)
        self.put(1)
        s = self.put(2, d)
        self.assertEqual(s['reopenings'][0]['status'], 'interrupted')
        self.put(3)
        out = stats.publish(self.db, self.root, NOW, NOW+stats.WEEK, review=self.audit)
        self.assertEqual([r['status'] for r in out['series'][4]['reopenings']], ['censored', 'interrupted'])
        self.assertEqual(out['version'], 6)

    def test_rejection_causes_exclude_absence_and_cover_previous_checks(self):
        d = feed()
        d['Coinbase'][0]['price'] = '101'
        s = self.put(0, d)
        self.assertEqual(s['rejections'], [dict(venue='Coinbase',reason='no_price',count=1,at=NOW)])
        # Simulate the recorded shape of a v2 check. No invention of a more specific cause.
        legacy = {venue:dict(flags=['unmatched'] if venue=='Coinbase' else [], last=NOW, matched=None,
                             notices=[]) for venue in venues.PAGES}
        with self.audit:
            self.audit.execute("UPDATE checks SET detail=? WHERE cid=?", (json.dumps(legacy), CID))
        s = stats.publish(self.db, self.root, NOW, NOW+1, review=self.audit)['series'][4]
        self.assertEqual(s['quality']['verdict'], 'unverified')
        self.assertEqual(s['rejections'][0]['reason'], 'unmatched')
        s = self.put(1, with_sample=False)
        self.assertEqual(s['quality']['verdict'], 'missing')
        self.assertEqual(s['quality']['venues']['Bitstamp']['evidence'], 'not_checked')
        self.assertEqual(len(s['rejections']), 1)
        d = feed(NOW+600)
        d['Bitstamp'][0]['date'] = str(NOW+539)
        s = self.put(2, d)
        self.assertIn('outside_window', {x['reason'] for x in s['rejections']})

    def test_no_fragment_without_compatible_fresh_trades(self):
        for i, bad in enumerate(('no_price','timing','halt','feed','small','missing')):
            at = NOW+i*300
            price = '100.09' if bad == 'small' else '105.00'
            d = feed(at, price)
            d['/api/v2/currencies/'][0]['withdrawal'] = 'Disabled'
            if bad == 'no_price':
                d['Coinbase'][0]['price'] = '200'
            if bad == 'timing':
                d['Coinbase'][0]['time'] = iso(at-64)
            if bad == 'halt':
                d['/products'][0]['trading_disabled'] = True
            if bad == 'feed':
                d.pop('BitstampStatus')
            s = self.put(i, d, price=price, with_sample=bad!='missing')
            self.assertEqual(s['fragmentation']['count'], 0, bad)
            self.assertFalse(s['verified'])
        d = feed(NOW+1800)
        d['/api/v2/currencies/'][0]['withdrawal'] = 'Disabled'
        s = self.put(6, d)
        self.assertEqual(s['fragmentation']['count'], 1)
        self.assertFalse(s['verified'])

    def test_return_needs_new_ordinary_pairs_after_transfer_restoration(self):
        state = slinky_report.recovery
        self.assertIsNone(state(self.put(0, price='100.03')))
        self.restricted(1)
        self.restricted(2, '100.05')
        self.assertEqual(state(self.restricted(3, '100.02')), 'transfers')
        # The trades in the check that detects restoration predate it.
        self.assertEqual(state(self.put(4, price='100.01')), 'waiting')
        self.assertEqual(state(self.put(5, with_sample=False)), 'missing')
        text = slinky_report.summary(json.loads((self.root/'report.json').read_text()))
        self.assertIn('Dernière comparaison · '+slinky_report.utc(NOW+1200), text)
        self.assertEqual(state(self.put(6, price='100.10')), 'wide')
        self.assertEqual(state(self.put(7, price='100.09')), 'first')
        self.assertEqual(state(self.put(9, price='100.01')), 'first')
        self.assertEqual(state(self.put(10, price='100.02')), 'confirmed')
        self.assertEqual(state(self.put(11, with_sample=False)), 'missing')
        self.assertEqual(state(self.restricted(12, halted=True)), 'trading')
        self.assertEqual(self.db.execute('SELECT count(*) FROM gaps').fetchone()[0], 10)

    def test_return_is_not_a_second_convergence_clock(self):
        self.restricted(0)
        self.put(1, with_sample=False)
        s = self.put(2, price='100.03')
        self.assertEqual(slinky_report.recovery(s), 'first')
        s = self.put(3, price='100.05')
        self.assertEqual(s['fragmentation']['clocks']['convergence'][0]['end'], NOW+900)
        self.assertEqual(slinky_report.recovery(s), 'confirmed')
        s['verified'][1].update(at=NOW+509, first=NOW+506, last=NOW+508)
        self.assertEqual(slinky_report.recovery(s), 'first')

    def test_report_distinguishes_trade_evidence(self):
        for i, (trades, expected) in enumerate(((None, 'flux indisponible'), ([], 'aucune transaction'),
                                                 ([{}], 'réponse invalide'), (feed()['Coinbase'], 'prix hors fenêtre'))):
            data = feed(NOW+i*300)
            data['Coinbase'] = trades
            self.put(i, data)
            text = slinky_report.summary(json.loads((self.root/'report.json').read_text()))
            line = next(line for line in text.split('TAO | bruts')[1].splitlines() if line.startswith('  Coinbase ·'))
            self.assertIn(expected, line)
            self.assertNotIn('contrôle non lancé', line)

    def test_prices_converge_during_transfer_lock_without_polluting_baseline(self):
        self.restricted(0, halted=True)
        s = self.restricted(1)
        self.assertEqual(s['fragmentation']['clocks']['trading'][0],
                         dict(venue='Coinbase', basis='observed', start=NOW, end=NOW+296,
                              seconds=296, status='measured'))
        self.assertEqual(self.restricted(2, '100.09')['quality']['verdict'], 'price_only')
        s = self.restricted(3, '100.01')
        f = s['fragmentation']
        self.assertIsNone(f['current'])
        self.assertEqual(f['clocks']['convergence'][0]['seconds'], 600)
        self.assertEqual(f['clocks']['transfers'][0]['status'], 'pending')
        self.assertEqual(s['reopenings'][0]['seconds'], 600)
        self.assertEqual((s['count'], s['checked'], s['verified_count'], f['count']), (4, 4, 0, 1))
        self.assertEqual(self.audit.execute('SELECT count(*) FROM price_only').fetchone()[0], 2)
        text = slinky_report.summary(json.loads((self.root/'report.json').read_text()))
        for part in ('Orbit Fragmentation', 'Coinbase sur Bitstamp', 'Convergence · paire',
                     '0 h 10 min 00 s', 'Transferts · Bitstamp', 'en attente'):
            self.assertIn(part, text)
        self.assertIsNone(self.put(4, {})['fragmentation']['clocks']['transfers'][0]['end'])
        s = self.put(5)
        self.assertEqual(s['fragmentation']['clocks']['transfers'][0]['seconds'], 1500)
        self.assertEqual(s['verified'][0]['baseline'], 0)
        self.assertEqual(s['verified_count'], 1)
        self.assertEqual(s['results']['1']['all']['episodes'], 0)

    def test_transfers_can_return_first_and_a_halt_interrupts_convergence(self):
        self.restricted(0)
        d = feed(NOW+300)
        d['/api/v2/markets/'][0]['trading'] = 'Disabled'
        clocks = self.put(1, d)['fragmentation']['clocks']
        self.assertEqual(clocks['trading'][0]['status'], 'pending')
        self.assertEqual(clocks['transfers'][0]['seconds'], 300)
        self.assertEqual(clocks['convergence'][0]['status'], 'interrupted')
        self.assertIsNone(clocks['convergence'][0]['seconds'])
        self.assertFalse(self.put(2, with_sample=False)['reopenings'])
        s = self.restricted(3)
        self.assertEqual(s['fragmentation']['clocks']['trading'][0]['seconds'], 599)
        out = stats.publish(self.db, self.root, NOW, NOW+stats.WEEK, review=self.audit)
        clocks = out['series'][4]['fragmentation']['clocks']
        self.assertEqual([x['status'] for x in clocks['convergence']], ['censored', 'interrupted'])
        self.assertEqual([x['status'] for x in clocks['transfers']], ['censored', 'measured'])

    def test_threshold_gaps_stale_and_non_matching_order_modes_reset_price_test(self):
        self.restricted(0, '100.10')
        self.restricted(1, '100.09')
        self.restricted(3, '100.02')
        self.restricted(4, '100.10')
        self.restricted(5, '100.01')
        for slot, issue in enumerate(('post_only', 'cancel_only', 'auction_mode', 'stale'), 6):
            at = NOW+slot*300
            d = feed(at, '100.01')
            d['/api/v2/currencies/'][0]['withdrawal'] = 'Disabled'
            if issue == 'stale':
                d['Coinbase'][0]['time'] = iso(at-400)
            else:
                d['/products'][0][issue] = True
            self.assertEqual(self.put(slot, d, price='100.01')['quality']['verdict'], 'blocked')
        f = self.restricted(10, '100.09')['fragmentation']
        self.assertEqual((f['count'], f['clocks']['convergence'][0]['status']), (2, 'pending'))
        f = self.put(11, price='100.09')['fragmentation']
        self.assertEqual(f['clocks']['convergence'][0]['seconds'], 3300)
        self.assertEqual(f['clocks']['transfers'][0]['seconds'], 3300)

    def test_summary_reads_full_raw_direction_across_reversals_and_preserves_history(self):
        self.restricted(0, '100.75')
        for i in range(1, 25):
            self.restricted(i, '100.25')
        s = self.restricted(25, '99.65')
        f = s['fragmentation']
        self.assertEqual((len(s['history']), f['count']), (24, 26))
        self.assertEqual(f['summary'], dict(at=NOW+7500, high='Bitstamp', low='Coinbase',
                                             high_counts={'Coinbase':25, 'Bitstamp':1},
                                             maximum=75, median=25, bps=s['history'][0]['bps']))
        self.assertEqual(len(f['clocks']['convergence']), 1)
        self.assertEqual(f['clocks']['convergence'][0]['start'], NOW)
        with self.audit:
            self.audit.execute('UPDATE fragments SET bps=12 WHERE slot=0')
        s = stats.publish(self.db, self.root, NOW, NOW+7500, review=self.audit)['series'][4]
        self.assertIsNone(s['fragmentation']['summary'])
        self.assertEqual(self.db.execute('SELECT bps FROM gaps WHERE slot=0').fetchone()[0], 75)

    def test_six_observed_events_deduplicate_repeated_gaps_and_simultaneous_halts(self):
        d = feed()
        d['/products'][0]['trading_disabled'] = True
        d['/api/v2/markets/'][0]['trading'] = 'Disabled'
        self.put(0, d)
        self.restricted(1)
        self.restricted(2)
        self.restricted(3, '100.05')
        self.restricted(4, '100.05')
        self.put(5)
        self.put(13, market=103)
        s = self.put(73, market=102)
        f = s['fragmentation']
        self.assertEqual(f['count'], 2)
        self.assertEqual([x['kind'] for x in f['timeline']],
                         ['restore', 'converged', 'split', 'resume', 'lock', 'halt'])
        self.assertEqual(f['timeline'][-1]['venue'], 'pair')
        self.assertEqual(f['timeline'][2]['high'], 'Coinbase')
        self.assertEqual(f['impact']['split']['1']['median'], 3)
        self.assertEqual(f['impact']['split']['6']['median'], 2)
        self.assertEqual(f['impact']['split']['24']['pending'], 1)
        self.assertIn('6', s['results'])
        text = slinky_report.summary(json.loads((self.root/'report.json').read_text()))
        self.assertIn('+6 h +2.000% USD', text)
        self.assertIn('Reprise confirmée', text)

    def test_timeline_limit_does_not_limit_whole_study_counts(self):
        for i in range(10):
            self.restricted(3*i)
            self.put(3*i+1, price='100.01')
            s = self.put(3*i+2, price='100.02')
        f = s['fragmentation']
        self.assertEqual(len(f['timeline']), 16)
        self.assertEqual(f['timeline'][0]['kind'], 'converged')
        self.assertEqual(f['impact']['split']['24']['pending'], 10)
        self.assertEqual(f['impact']['split']['1']['n'], 6)

    def test_existing_v3_fragments_survive_reopening_the_review_database(self):
        self.restricted(0)
        self.restricted(1, '100.22')
        # v3 had market states and fragment rows, but no price_only or funding field.
        with self.audit:
            self.audit.execute('DROP TABLE price_only')
            for row in self.audit.execute('SELECT slot,detail FROM checks WHERE cid=?', (CID,)).fetchall():
                info = json.loads(row['detail'])
                for venue in info.values():
                    venue.pop('funding')
                self.audit.execute('UPDATE checks SET detail=? WHERE slot=? AND cid=?',
                                   (json.dumps(info), row['slot'], CID))
        self.audit.close()
        raw = (self.root/'study.sqlite').read_bytes()
        self.audit = stats.open_review(self.root/'review.sqlite', NOW)
        self.addCleanup(self.audit.close)
        report = stats.publish(self.db, self.root, NOW, NOW+305, review=self.audit)
        self.assertEqual(raw, (self.root/'study.sqlite').read_bytes())
        f = report['series'][4]['fragmentation']
        self.assertEqual(f['summary']['median'], 21)
        self.assertEqual(f['summary']['high_counts']['Coinbase'], 2)
        self.assertEqual(f['clocks']['transfers'][0]['start'], NOW)
        self.assertEqual(self.put(2)['fragmentation']['clocks']['transfers'][0]['seconds'], 600)
        self.assertEqual(slinky_report.percent(12.34565), '0.1234565%')

    def test_dated_notices_are_not_observed_downtime_or_inferred_transfer_recovery(self):
        d = feed()
        alert = notice('TAO trading suspended and transfers disabled', '')
        alert['status'] = 'monitoring'
        alert['incident_updates'] = [
            dict(created_at=iso(NOW-250), body='Trading halted. Deposits and withdrawals disabled.'),
            dict(created_at=iso(NOW-100), body='Trading resumed.'),
            dict(created_at=iso(NOW-50), body='Deposits re-enabled.')]
        d['CoinbaseStatus']['incidents'] = [alert]
        s = self.put(0, d)
        clocks = s['fragmentation']['clocks']
        self.assertEqual(clocks['trading'], [dict(start=NOW-250, end=NOW-100, seconds=150,
                         basis='announced', venue='Coinbase', status='measured')])
        self.assertEqual(s['reopenings'][0]['detected'], NOW)
        self.assertEqual(clocks['transfers'][0]['status'], 'pending')
        self.assertIsNone(self.put(1)['fragmentation']['clocks']['transfers'][0]['end'])
        alert['incident_updates'].append(dict(created_at=iso(NOW+550), body='Sends and receives restored.'))
        d = feed(NOW+600)
        d['CoinbaseStatus']['incidents'] = [alert]
        s = self.put(2, d)
        self.assertEqual(s['quality']['verdict'], 'price_only')
        self.assertEqual(s['fragmentation']['clocks']['transfers'], [dict(start=NOW, end=NOW+600,
                         seconds=600, basis='observed', venue='Coinbase', status='measured')])
        self.assertEqual(s['fragmentation']['count'], 1)
        self.assertEqual(s['fragmentation']['clocks']['convergence'][0]['status'], 'pending')

    def test_only_the_same_notice_can_close_a_coinbase_transfer_restriction(self):
        def incident(slot, ref, end):
            d = feed(NOW+slot*300)
            alert = notice('TAO deposits suspended', '')
            alert['id'] = ref
            alert['incident_updates'] = [dict(created_at=iso(NOW-250), body='TAO deposits suspended.')]
            if end:
                alert['incident_updates'].append(dict(created_at=iso(end), body='TAO transfers resumed.'))
            d['CoinbaseStatus']['incidents'] = [alert]
            return self.put(slot, d)['fragmentation']['clocks']['transfers'][0]

        self.assertEqual(incident(0, 'incident1234', None)['status'], 'pending')
        self.assertEqual(incident(1, 'incident1235', NOW+150)['status'], 'pending')
        self.assertEqual(incident(2, 'incident1234', NOW-100)['status'], 'pending')
        self.assertEqual(incident(3, 'incident1234', NOW+850)['seconds'], 900)


class UpgradeTests(unittest.TestCase):
    def test_checked_upgrade_and_rollback(self):
        deadline = dt.datetime.fromtimestamp(NOW+stats.WEEK, dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
        status = f'Private study slots=25 comparisons=40 seen CEX/CEX=5/5 CEX/DEX=2/2 ends={deadline}'
        for mode in ('ok', 'changed', 'failure', 'reduced', 'deadline', 'repeated', 'v2', 'v3', 'v4', 'v5', 'lost_verified'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temp:
                root = Path(temp).resolve()
                prior = mode[1:] if mode in ('v2', 'v3', 'v4', 'v5') else '5' if mode == 'lost_verified' else None
                files = {root/'orbit_slinky.py': b'v6\n', root/'orbit_venues.py': b'new\n',
                         root/'orbit_fragmentation.py': b'module\n', root/'orbit_tao.py': b'tao\n', root/deploy.UNIT:b'v1\n'}
                for path, data in files.items():
                    if mode == 'repeated':
                        path.write_bytes(data)
                    elif path.name != 'orbit_tao.py' and (prior in ('4', '5') or
                            path.name != 'orbit_fragmentation.py' and (prior or path.name != 'orbit_venues.py')):
                        path.write_bytes(b'changed' if mode=='changed' else b'v1\n')
                (root/'slinky').write_bytes(b'trusted')
                state = {'ActiveState':'active','UnitFileState':'enabled','StatusText':status}
                if mode == 'repeated':
                    state['StatusText'] += ' v6 verified=1'
                if prior:
                    state['StatusText'] += f' v{prior} verified=1'
                def systemctl(action, unit):
                    if action == 'start':
                        if (root/'orbit_slinky.py').read_bytes() == b'v1\n':
                            state['StatusText'] = status+(f' v{prior} verified=1' if prior else '')
                        elif mode == 'failure':
                            raise ValueError('startup')
                        else:
                            state['StatusText'] = status+' v6 verified=1'
                            if mode == 'lost_verified':
                                state['StatusText'] = status+' v6 verified=0'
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
                    if mode in ('ok', 'repeated', 'v2', 'v3', 'v4', 'v5'):
                        deploy.upgrade(files)
                        self.assertEqual((root/'orbit_slinky.py').read_bytes(), b'v6\n')
                        self.assertEqual(ctl.call_count, 0 if mode == 'repeated' else 2)
                    else:
                        with self.assertRaises(ValueError):
                            deploy.upgrade(files)
                        self.assertEqual((root/'orbit_venues.py').exists(), bool(prior))
                        self.assertEqual((root/'orbit_fragmentation.py').exists(), prior in ('4', '5'))
                        self.assertFalse((root/'orbit_tao.py').exists())
                        if mode != 'changed':
                            self.assertEqual((root/'orbit_slinky.py').read_bytes(), b'v1\n')
                        else:
                            ctl.assert_not_called()
