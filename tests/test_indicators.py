"""Model checks on synthetic paths only. No requests or market snapshots."""
import copy
import json
import math
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import orbit_indicators as ind
from test_builder import b, v

START = 1767225600
DAY = ind.DAY


def market(stamp=START, count=24):
    rows = []
    for i in range(count):
        c = dict(id='bitcoin' if i == 0 else f'test-{i}', name=f'Test {i}', symbol=f't{i}',
                 last_updated=ind.iso(stamp), current_price=100, total_volume=i+1, market_cap=1000)
        for period, field in ind.FIELDS.items():
            c[field] = (i % 5 - 2) * (3 if period == '7d' else 1)
        rows.append(c)
    rows[1][ind.FIELDS['24h']] = 25
    rows[1]['total_volume'] = 30000
    return rows


def event(data, kind='high-24h', horizon=1):
    return next(row for row in data['journal'] if row['kind'] == kind and row['horizon'] == horizon)


class IndicatorsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def update(self, seconds=0, rows=None):
        data = ind.update(self.root, rows or market(START+seconds), ind.iso(START+seconds), True)
        if data:
            self.assertTrue(v.valid_indicators(data, {'ok': True, 'fetched_at': ind.iso(START+seconds)}))
        return data

    def test_synchronized_only_no_write_for_undated_stale_or_too_few_assets(self):
        for value in (None, 'bad', ind.iso(START-601), ind.iso(START+61)):
            rows = market()
            rows[0]['last_updated'] = value
            self.assertIsNone(self.update(rows=rows))
        self.assertIsNone(self.update(rows=market(count=19)))
        self.assertEqual(list(self.root.iterdir()), [])
        rows = market()
        rows[1]['last_updated'] = ind.iso(START-61)
        rows[2]['last_updated'] = ind.iso(START-60)
        result = self.update(rows=rows)
        self.assertNotIn('test-1', result['metrics'])
        self.assertIn('test-2', result['metrics'])
        self.assertIsNone(self.update(-30))

    def test_cold_start_no_duplicate_and_no_forward_filling(self):
        first = self.update()
        self.assertEqual(first, self.update())
        self.assertEqual(first['metrics']['test-1'], {'days': 0, 'activityDays': 0})
        self.assertEqual(first['pairs'], [])
        self.assertEqual(event(first)['pending'], 1)
        self.assertIsNone(event(first)['median'])
        self.assertEqual(event(self.update(300))['pending'], 1)
        missed = self.update(DAY + 601)
        self.assertEqual(event(missed)['missed'], 1)
        self.assertIsNone(missed['sample'])
        self.assertEqual(missed['metrics'], {})
        self.assertEqual(self.update(2*DAY)['metrics']['test-1']['days'], 0)
        self.assertEqual(self.update(3*DAY)['metrics']['test-1']['days'], 1)

    def test_episode_rearms_after_exit_and_membership_is_frozen(self):
        self.update()
        quiet = market(START+300)
        quiet[1][ind.FIELDS['24h']] = 0
        self.update(300, quiet)
        self.assertEqual(event(self.update(600))['pending'], 2)
        final = market(START+DAY, 40)
        for i, c in enumerate(final):
            c['current_price'] = 105 if i < 24 else 250
        final[0]['current_price'] = 110
        final[1]['current_price'] = 90
        row = event(self.update(DAY, final))
        self.assertEqual((row['pending'], row['n'], row['wins'], row['losses']), (1, 1, 0, 1))
        self.assertAlmostEqual(row['median'], -10)
        self.assertAlmostEqual(row['worst'], -10)
        self.assertAlmostEqual(row['market'], 5)
        later = market(START+7*DAY)
        later[1]['current_price'] = 120
        result = event(self.update(7*DAY, later), horizon=7)
        self.assertEqual(result['wins'], 1)
        self.assertAlmostEqual(result['median'], 20)
        db = ind.private_store(self.root)
        try:
            self.assertEqual(db.execute('SELECT count(*) FROM entries WHERE stamp<=?', (START,)).fetchone()[0], 0)
        finally:
            db.close()
        self.assertFalse(any(row['kind']=='high-24h' and row['n'] for row in self.update(40*DAY)['journal']))

    def test_interim_examples_use_new_aligned_prices_and_never_settle_early(self):
        first = self.update()
        for days in (1, 7):
            entry = event(first, horizon=days)
            self.assertEqual(entry['nextDue'], ind.iso(START+days*DAY))
            self.assertEqual(entry['examples'], [{'id':'test-1', 'since':ind.iso(START), 'change':None}])
        self.assertIsNone(event(self.update(120))['examples'][0]['change'])
        rows = market(START+300)
        rows[1]['current_price'] = 95
        interim = event(self.update(300, rows))
        self.assertAlmostEqual(interim['examples'][0]['change'], -5)
        self.assertIsNone(interim['median'])
        self.assertEqual((interim['n'], interim['losses'], interim['pending']), (0, 0, 1))
        rows = market(START+600)
        rows[1]['last_updated'] = ind.iso(START+539)
        self.assertEqual(event(self.update(600, rows))['examples'], [])
        rows = market(START+DAY)
        rows[1]['current_price'] = 105
        outcome = self.update(DAY, rows)
        self.assertEqual(event(outcome)['examples'], [])
        self.assertIsNone(event(outcome)['nextDue'])
        self.assertAlmostEqual(event(outcome)['median'], 5)
        self.assertAlmostEqual(event(outcome, horizon=7)['examples'][0]['change'], 5)
        self.assertEqual(event(outcome, horizon=7)['n'], 0)

    def test_interim_examples_are_bounded_and_do_not_disclose_entry_prices(self):
        data = self.update()
        source = {'ok': True, 'fetched_at': data['asOf']}
        self.assertTrue(any(len(r['examples']) == 3 for r in data['journal']))
        for row in data['journal']:
            self.assertLessEqual(len(row['examples']), min(3, row['pending']))
        for patch_row in ({'nextDue': data['observed']}, {'nextDue': None}, {'nextDue': ind.iso(START+DAY+1)},
                          {'examples': [None]}, {'examples': [*event(data)['examples']]*2}):
            bad = copy.deepcopy(data)
            event(bad).update(patch_row)
            self.assertFalse(v.valid_indicators(bad, source))
        for patch_item in ({'price': 100}, {'id': 'bitcoin'}, {'id': '../bad'}, {'change': 0},
                           {'since': ind.iso(START-60)}, {'change': True}):
            bad = copy.deepcopy(data)
            event(bad)['examples'][0].update(patch_item)
            self.assertFalse(v.valid_indicators(bad, source))
        for row in data['journal']:
            del row['examples'], row['nextDue']
        self.assertTrue(v.valid_indicators(data, source))

    def test_missing_exit_does_not_count_as_loss_or_win(self):
        self.update()
        rows = market(START+DAY)
        rows.pop(1)
        result = event(self.update(DAY, rows))
        self.assertEqual((result['missed'], result['n'], result['losses'], result['wins']), (1, 0, 0, 0))
        self.assertIsNone(result['market'])

    def test_ninety_days_risk_rank_and_pair_order(self):
        prices = [100.0] * 24
        for day in range(91):
            rows = market(START + day * DAY)
            for i, c in enumerate(rows):
                if day:
                    prices[i] *= 1 + (1 if day % 2 else -1) * [.01, .02, -.01, 0][i % 4]
                c['current_price'] = prices[i]
            rows[1]['total_volume'] = day + 1
            data = self.update(day * DAY, rows)
            m = data['metrics']['test-1']
            if day < 7:
                self.assertNotIn('vol7', m)
            if day < 30:
                self.assertNotIn('beta30', m)
                self.assertEqual(data['pairs'], [])
            if day < 90:
                self.assertNotIn('rank90', m)
                self.assertNotIn('corr90', m)
        self.assertEqual(m['days'], 90)
        self.assertEqual(m['rank90'], 100)
        self.assertAlmostEqual(m['vol30'], 2 * math.sqrt(30/29))
        self.assertAlmostEqual(m['corr90'], 1)
        self.assertAlmostEqual(m['beta30'], 2)
        self.assertEqual(m['resist30'], 0)
        self.assertEqual(m['downDays30'], 15)
        self.assertAlmostEqual(data['metrics']['test-2']['beta90'], -1)
        self.assertEqual(data['metrics']['test-2']['resist90'], 100)
        self.assertEqual(data['pairs'][:6], [1, -1, -1, None, None, None])
        self.assertNotIn('current_price', json.dumps(data))
        self.assertNotIn('total_volume', json.dumps(data))
        self.assertEqual(event(data, 'intense')['pending'], 1)

    def test_drawdown_breakout_and_undefined_denominators(self):
        output = ind.risk([0]*27 + [20, -10, -20], [0]*30)
        self.assertAlmostEqual(output['drawdown30'], -28)
        self.assertIsNone(output['beta30'])
        self.assertIsNone(output['corr30'])
        self.assertNotIn('resist30', output)
        self.assertTrue(ind.risk([1, -1]*10 + [0]*10 + [10], [])['expansion'])
        self.assertFalse(ind.risk([0]*31, [])['expansion'])
        self.assertIsNone(ind.turnover({'market_cap': 0, 'total_volume': 10}))
        self.assertIsNone(ind.turnover({'market_cap': 1e-250, 'total_volume': 1e250}))

    def test_private_permissions_links_and_transaction_rollback(self):
        with patch.object(ind, 'record_events', side_effect=ValueError('broken')):
            with self.assertRaises(ValueError):
                self.update()
        self.assertEqual(self.update(300)['since'], ind.iso(START + 300))
        directory = self.root / '.orbit-indicators'
        self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
        self.assertEqual((directory / 'v1.sqlite3').stat().st_mode & 0o777, 0o600)
        directory.chmod(0o755)
        with self.assertRaises(ValueError):
            self.update(600)
        directory.rename(self.root / 'moved')
        directory.symlink_to(self.root / 'moved')
        with self.assertRaises(ValueError):
            self.update(600)

    def test_validator_rejects_bad_shapes_and_private_fields(self):
        first = self.update()
        source = {'ok': True, 'fetched_at': first['asOf']}
        for bad in ({'pairs': [1]}, {'pairIds': ['x','x']}, {'journal': ['x']}, {'since': 'bad'},
                    {'secret': 'bad'}, {'metrics': {'bitcoin': {'days': 1, 'activityDays': 0, 'price': 24}}}):
            self.assertFalse(v.valid_indicators({**first, **bad}, source))
        bad = copy.deepcopy(first)
        bad['journal'][0]['wins'] = 1
        self.assertFalse(v.valid_indicators(bad, source))
        self.assertFalse(v.valid_indicators(first, {'ok': False}))

    def test_python_and_browser_agree_on_signal_families(self):
        rows = market()
        code = """
const C=require('./web/core.js'),raw=JSON.parse(require('fs').readFileSync(0,'utf8'));
const s=C.normalizeSnapshot(raw),out={};
for(const tf of Object.keys(C.TF)){
  for(const [id,r] of C.analyze(s,tf,Date.parse(raw.snapshot)).byId){
    const row=out[id]??={};
    for(const e of r.events){
      if(e.kind==='price')row[tf]=(r.priceZ>0?'high-':'low-')+tf;
      if(e.kind==='activity')row.volume='volume';
      if(e.pattern)row.pattern=e.pattern;
    }
    if(r.rotation&&r.rotation.phase!=='neutral')row.rotation=r.rotation.phase;
  }
}
process.stdout.write(JSON.stringify(out));
"""
        raw = json.dumps({'snapshot': ind.iso(START), 'coins': rows})
        actual = subprocess.check_output(['node', '-e', code], cwd=Path(__file__).parents[1], text=True, input=raw)
        expected = ind.readings({c['id']: c for c in rows})
        self.assertEqual(json.loads(actual), {k: {p: v for p, v in e.items() if v} for k, e in expected.items()})

    def test_fast_and_final_publications_share_history_and_failure_is_isolated(self):
        captured = []
        with patch.multiple(b, OUT_DIR=str(self.root), LOGO_DIR=str(self.root), TOP=24, LOGO_FETCH_PER_RUN=0), \
                patch.object(b, 'get_markets', return_value=market()), patch.object(b, 'utc_now', return_value=ind.iso(START)), \
                patch.object(b, 'get_context', return_value=({}, {'alternative_me': {'ok': False}, 'coingecko_votes': {'ok': False}})), patch.object(b, 'cg', return_value={}), \
                patch.object(b, 'get_macro', return_value=(None, {'ok': False})), patch.object(b, 'load_previous', return_value={}), \
                patch.object(b, 'publish_snapshot', side_effect=captured.append):
            b.build()
            self.assertEqual(captured[0]['indicators'], captured[1]['indicators'])
            self.assertEqual(captured[1]['indicators']['version'], 1)
            with patch.object(ind, 'update', side_effect=OSError('unavailable')):
                b.build()
            self.assertIsNone(captured[-1]['indicators'])
            self.assertEqual(captured[-1]['count'], 24)
