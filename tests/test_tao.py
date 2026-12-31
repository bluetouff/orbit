"""Private TAO probes. All venue responses and timestamps here are offline fixtures."""
import json
from unittest.mock import patch

import orbit_slinky as pilot
import orbit_slinky_stats as stats
import orbit_tao as tao
from scripts import slinky_report
from test_venues import NOW, ReviewFixture, feed


class TaoTests(ReviewFixture):
    def incident(self):
        self.restricted(0)
        self.put(1, with_sample=False)  # funds restored
        return NOW+300

    def test_metrics_diagnose_each_venue_without_changing_samples(self):
        def metric(source, at, symbol='TAO'):
            label = '{id="'+symbol+'/USD",provider="'+source+'_ws"} '
            return 'side_car_provider_price'+label+'100\nside_car_provider_last_updated_id'+label+str(at)+'\n'
        seen = {}
        payload = metric('coinbase', NOW)+metric('bitstamp', NOW-301)
        self.assertEqual(pilot.cex(payload, NOW), pilot.cex(payload, NOW, seen))
        self.assertEqual(seen, {'Coinbase': NOW})
        pilot.cex(metric('bitstamp', NOW+1)+metric('bitstamp', NOW, 'ETH'), NOW, seen)
        self.assertNotIn('Bitstamp', seen)
        s = self.put(0, with_sample=False, seen=seen)
        self.assertEqual(s['tao']['seen']['Coinbase'], dict(count=1, at=NOW))
        self.assertEqual(s['tao']['seen']['Bitstamp'], dict(count=0, at=None))
        self.assertEqual(s['tao']['reason'], 'inactive')
        self.assertEqual(s['tao']['calls'], 0)
        self.assertEqual(s['count'], 0)

    def test_after_fifteen_minutes_two_independent_pairs_leave_slinky_unchanged(self):
        anchor = self.incident()
        first = self.put(3, with_sample=False)['tao']
        self.assertEqual((first['anchor'], first['reason'], first['calls']), (anchor,'waiting',0))
        s = self.put(4, price='100.09', with_sample=False)
        self.assertEqual((s['tao']['reason'],s['tao']['calls'],slinky_report.recovery(s)), ('rescue',2,'first'))
        # Immediate follow-up below 10 bp, even though 15 minutes have not elapsed.
        s = self.put(5, price='100.01', with_sample=False)
        w = s['tao']
        self.assertEqual((w['confirmed'],w['added'],w['calls']), (NOW+1500,2,4))
        self.assertEqual(slinky_report.recovery(s), 'confirmed')
        self.assertEqual((s['count'],s['checked'],s['verified_count']), (1,1,0))
        self.assertEqual(s['quality']['verdict'], 'missing')
        self.assertEqual(s['fragmentation']['clocks']['convergence'][0]['status'], 'pending')
        self.assertEqual(self.db.execute("SELECT count(*) FROM gaps").fetchone()[0], 1)
        self.assertEqual(self.audit.execute("SELECT count(*) FROM gaps").fetchone()[0], 0)
        self.assertEqual(s['results']['1']['all']['episodes'], 0)
        report = json.loads((self.root/'report.json').read_text())
        self.assertNotIn('tao', report['series'][3])
        self.assertIn('v6 verified=0', pilot.status_line(report))
        text = slinky_report.summary(report)
        for part in ('Retour TAO confirmé', '4/8 requêtes', '2/5 (40.0%)', 'Hors série Slinky'):
            self.assertIn(part, text)
        s = self.put(9, with_sample=False)
        self.assertEqual((s['tao']['reason'],s['tao']['calls'],slinky_report.recovery(s)), ('done',4,'missing'))
        self.restricted(10)
        self.put(11, with_sample=False)
        w = self.put(14, with_sample=False)['tao']
        self.assertEqual((w['anchor'], w['confirmed'], w['reason']), (NOW+3300,None,'rescue'))

    def test_reuse_unmatched_tapes_never_promotes_the_raw_gap(self):
        self.incident()
        # Slinky saw 102 USD, but the tape only contains 100.04 USD.
        s = self.put(2, feed(NOW+600,'100.04'), price='102')
        self.assertEqual((s['tao']['reason'],s['tao']['calls']), ('reuse',0))
        self.assertEqual((s['history'][0]['bps'],s['history'][0]['verdict']), (200,'blocked'))
        self.assertEqual(s['tao']['history'][0]['bps'],4)
        self.assertEqual(slinky_report.recovery(s),'first')
        s = self.put(3, price='100.03')
        self.assertEqual(s['verified_count'],1)
        self.assertEqual(s['tao']['calls'],0)
        self.assertEqual(slinky_report.recovery(s),'confirmed')

    def test_summary_rejects_bad_evidence_and_unconfirmed_restoration(self):
        self.incident()
        self.put(4, price='100.01', with_sample=False)
        self.put(5, price='100.03', with_sample=False)
        raw = (self.root/'report.json').read_text()
        for key, value in (('calls', 9), ('anchor', NOW+299), ('confirmed', NOW+1501)):
            report = json.loads(raw)
            report['series'][4]['tao'][key] = value
            with self.assertRaises(ValueError):
                slinky_report.summary(report)
        for key, value in (('bps', -1), ('first', NOW+1300), ('source', 'invalid')):
            report = json.loads(raw)
            for group in ('recent', 'history'):
                report['series'][4]['tao'][group][0][key] = value
            with self.assertRaises(ValueError):
                slinky_report.summary(report)
        report = json.loads(raw)
        report['series'][4]['quality']['venues']['Bitstamp']['funding'] = 'unknown'
        with self.assertRaises(ValueError):
            slinky_report.summary(report)

    def test_follow_up_after_ordinary_pair_never_reuses_transactions(self):
        self.incident()
        self.put(2,price='100.05')
        s = self.put(3,feed(NOW+600,'100.05'),with_sample=False)
        self.assertEqual((s['tao']['reason'],s['tao']['calls']), ('Bitstamp_empty',1))
        self.assertIsNone(s['tao']['confirmed'])
        self.assertEqual(s['tao']['added'],0)
        self.put(4,price='100.09')
        s = self.put(5,price='100.04',with_sample=False)
        self.assertEqual([x['source'] for x in s['tao']['recent']],['rescue','slinky'])
        self.assertEqual(slinky_report.recovery(s),'confirmed')

    def test_ten_bp_is_not_a_follow_up_and_missed_cycle_resets(self):
        self.incident()
        s = self.put(4,price='100.10',with_sample=False)
        self.assertEqual(slinky_report.recovery(s),'wide')
        self.assertEqual(self.put(5,with_sample=False)['tao']['calls'],2)
        self.put(7,price='100.02',with_sample=False)
        self.assertEqual(self.put(9,with_sample=False)['tao']['reason'],'waiting')
        self.assertIsNone(self.put(10,price='100.02',with_sample=False)['tao']['confirmed'])

    def test_bitstamp_gate_invalid_cooldown_and_quota_survive_restart(self):
        self.incident()
        at = NOW+1200
        data = feed(at)
        data['Bitstamp'] = []
        w = self.put(4,data,with_sample=False)['tao']
        self.assertEqual((w['calls'],w['reason']), (1,'Bitstamp_empty'))
        with self.audit:
            self.audit.execute("INSERT INTO cooldown VALUES ('Coinbase',?,429)",(at+901,))
        self.assertEqual(self.put(7,with_sample=False)['tao']['reason'],'paused')
        data['Bitstamp'] = [{}]
        self.assertEqual(self.put(8,data,with_sample=False)['tao']['reason'],'Bitstamp_error')
        self.assertFalse(self.db.execute('SELECT * FROM cooldown').fetchall())
        db = stats.open_review(self.root/'review.sqlite',NOW)
        self.addCleanup(db.close)
        self.assertEqual(tao.used(db,NOW+2400),2)
        self.assertEqual(db.execute("SELECT count(*) FROM tao_calls WHERE venue='Coinbase'").fetchone()[0],0)

    def test_rolling_limit_counts_failed_requests_and_timeouts(self):
        self.incident()
        with patch.object(tao.time,'time',return_value=NOW+1200):
            def timeout(*_):
                raise pilot.BudgetExpired
            with self.assertRaises(pilot.BudgetExpired):
                tao.probe(self.audit,4,NOW,timeout,NOW+stats.WEEK)
        self.assertEqual(tao.used(self.audit,NOW+1200),1)
        for slot in (5,6,7,8,9,10,11):
            with patch.object(tao.time,'time',return_value=NOW+slot*300):
                tao.probe(self.audit,slot,NOW,lambda venue,path: feed(NOW+slot*300)[venue],NOW+stats.WEEK)
        self.assertEqual(tao.used(self.audit,NOW+3300),7)
        self.assertEqual(tao.used(self.audit,NOW+4801),6)

    def test_interrupted_rescue_cannot_undo_either_commit(self):
        self.incident()
        with patch.object(tao, 'probe', side_effect=pilot.BudgetExpired), self.assertRaises(pilot.BudgetExpired):
            self.put(4, with_sample=False)
        self.audit.rollback()
        report = stats.publish(self.db, self.root, NOW, NOW+1200, review=self.audit)
        s = report['series'][4]
        self.assertEqual((report['slots'], s['count'], s['quality']['verdict']), (3, 1, 'missing'))
        self.assertEqual((s['tao']['reason'], s['tao']['added']), ('unchecked', 0))
        self.assertEqual(self.put(5, with_sample=False)['tao']['reason'], 'rescue')

    def test_full_hour_limit_is_shared_and_persistent(self):
        for slot in range(6):
            with patch.object(tao.time,'time',return_value=NOW+slot*300):
                result = tao.probe(self.audit,slot,NOW-5,lambda v,p: feed(NOW+slot*300)[v],NOW+stats.WEEK)
                self.assertEqual(result[0], 'rescue' if slot<4 else 'budget')
        db = stats.open_review(self.root/'review.sqlite',NOW)
        self.addCleanup(db.close)
        self.assertEqual(tao.used(db,NOW+3600),8)
        self.assertEqual(tao.used(db,NOW+3601),6)

    def test_pairing_uses_time_only_and_discards_conflicting_seconds(self):
        tapes = {'Coinbase':[(NOW,200),(NOW-80,101),(NOW-81,100.01)],'Bitstamp':[(NOW-90,100)]}
        self.assertEqual(tao.pair(tapes,NOW-300,NOW)['bps'],100)
        tapes['Coinbase'].append((NOW-80,103))
        self.assertEqual(tao.pair(tapes,NOW-300,NOW)['bps'],1)
        self.assertIsNone(tao.pair(tapes,NOW-89,NOW))
        tapes['Coinbase'] = [(NOW-30,100.01)]
        self.assertEqual(tao.pair(tapes,NOW-300,NOW)['bps'],1)
        tapes['Coinbase'] = [(NOW-29,100.01)]
        self.assertIsNone(tao.pair(tapes,NOW-300,NOW))

    def test_restrictions_and_missing_controls_veto_reuse(self):
        self.incident()
        d = feed(NOW+1200)
        d.pop('CoinbaseStatus')
        self.assertEqual(self.put(4,d)['tao']['reason'],'blocked')
        self.restricted(5)
        s = self.put(8,{},with_sample=False)
        self.assertEqual((s['tao']['reason'],s['tao']['added'],s['tao']['calls']),('blocked',0,0))
        self.assertIsNone(s['tao']['anchor'])
