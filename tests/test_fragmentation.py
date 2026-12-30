"""Offline checks for event timing, comparability and raw-quote isolation."""
import unittest
import tempfile
from pathlib import Path

import orbit_fragmentation as frag
import orbit_slinky_stats as stats


START = 1770000000
END = START + stats.WEEK
CID = 'bittensor'


class ReactionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db, _ = stats.open_study(Path(tmp.name)/'study.sqlite', START)
        self.addCleanup(self.db.close)

    def put(self, slot, price=100, btc=50, lag=0, btc_lag=0):
        at = START+slot*stats.STEP
        rows = {CID: (at-lag, price, at-btc_lag, btc, None, None),
                'bitcoin': (at-btc_lag, btc, at-btc_lag, btc, None, None)}
        self.assertTrue(stats.reserve(self.db, slot))
        stats.record(self.db, slot, {}, rows, at, raw=True)

    def score(self, slot, now=END, cid=CID):
        row = dict(kind='split', at=START+slot*stats.STEP, venue='pair')
        impact = frag.reactions(self.db, cid, [row], now, END)
        return row, impact['split']

    def test_horizons_same_asset_ratio_no_lookahead_and_no_btc_self_comparison(self):
        for slot in range(38):
            self.put(slot)
        # 25 earlier one-hour windows ended before the event. The window ending on it is excluded.
        self.put(49, 90, 60)
        first, _ = self.score(37, START+49*300)
        self.assertEqual(first['1'], dict(status='measured', at=START+49*300, usd=-10, vs_btc=-25,
                                          n=25, p90=0))
        self.assertEqual(first['6']['status'], 'pending')
        self.put(109, 110, 50)
        self.put(325, 111, 55)
        row, m = self.score(37)
        self.assertEqual(first['1'], row['1'])
        self.assertEqual([row[h]['usd'] for h in ('1','6','24')], [-10,10,11])
        self.assertEqual((m['1']['ranked'], m['1']['unusual'], m['1']['median']), (1,1,-10))
        self.assertEqual((m['6']['n'], m['6']['ranked'], row['24']['p90']), (1,0,None))
        btc, _ = self.score(37, cid='bitcoin')
        self.assertEqual(btc['1']['usd'], 20)
        self.assertIsNone(btc['1']['vs_btc'])

    def test_aligned_first_quote_and_first_valid_future_window(self):
        self.put(0, 60, lag=1)
        self.put(1, 200, btc_lag=61)
        self.put(2, 100)
        self.put(14, 199, btc_lag=1)
        self.put(15, 198, lag=301, btc_lag=301)
        self.put(16, 105)
        self.put(17, 200)
        row, _ = self.score(0)
        self.assertEqual(row['base'], START+600)
        self.assertEqual(row['1']['at'], START+4800)
        self.assertEqual(row['1']['usd'], 5)
        self.assertEqual(self.score(0, START+4799)[0]['1']['status'], 'pending')

    def test_no_backfill_or_zero_when_price_or_study_time_is_missing(self):
        self.put(3)
        self.put(18, 123)
        row, group = self.score(0)
        self.assertIsNone(row['base'])
        self.assertEqual((group['1']['missing'],group['1']['median']), (1,None))
        self.assertEqual(self.score(0, START+590)[0]['1']['status'], 'pending')
        self.assertEqual(self.score(3)[0]['1']['status'], 'missing')
        self.put(2004)
        self.assertEqual(self.score(2004)[0]['1']['status'], 'censored')

    def test_strict_percentile_minimum_and_duplicate_snapshots(self):
        for slot in range(38):
            self.put(slot, lag=300 if slot==1 else 0, btc_lag=300 if slot==1 else 0)
        self.put(48)
        self.put(49)
        self.assertEqual(self.score(36)[0]['1']['n'], 23)
        self.assertIsNone(self.score(36)[0]['1']['p90'])
        row, group = self.score(37)
        self.assertEqual(row['1']['n'], 24)
        self.assertEqual((group['1']['ranked'], group['1']['unusual']), (1,0))

    def test_rank_is_nearest_rank_on_absolute_moves_not_a_maximum(self):
        for slot in range(37):
            self.put(slot, 90 if slot==1 else 95 if slot in (2,3) else 100)
        self.put(48, 94)
        row, group = self.score(36)
        self.assertEqual(row['1']['p90'], 5.26316)
        self.assertEqual(group['1']['unusual'], 1)
