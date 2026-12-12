"""Prospective Observatory behaviour against synthetic provider quotes only."""
import copy
import json
from pathlib import Path
import re
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import orbit_indicators as ind
import orbit_observatory as obs
import orbit_radar as radar
import orbit_research as rs
from test_builder import v
from test_indicators import START, DAY, market
from test_research import check, mcp, risk, snapshot

HOUR = obs.HOUR


def quotes(at=START, count=24):
    return {c['id']: c for c in market(at, count)}


def evidence():
    return dict(settled=[], entries={}, stress={}, reversals={})


class ObservatoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = ind.private_store(self.root)
        self.addCleanup(self.db.close)
        obs.init(self.db)

    def test_base_shift_needs_two_fresh_quotes_confirmation_and_peak_retention(self):
        hits, prior = {}, {}
        def step(t, relative, price, btc_time=None):
            radar.step(hits, ['a'], t, {'a': dict(relative=relative)},
                       {'a': (t, price), 'bitcoin': (t if btc_time is None else btc_time, 100)}, prior)
            if hits:
                return obs.quality(dict(watch=dict(hits=hits)), dict(wave=dict(hits=[dict(id='a')])))['a']
        step(0, .4, 100)
        self.assertEqual(step(300, .75, 100)['phase'], 'rolling')
        self.assertEqual(step(600, 1, 101)['phase'], 'rolling')
        confirmed = step(1200, 1, 102)
        self.assertEqual(confirmed['phase'], 'confirmed')
        self.assertAlmostEqual(confirmed['peak'], 2)
        self.assertEqual(step(1300, 1, 101)['phase'], 'confirmed')
        self.assertAlmostEqual(step(1400, 1, 100.75)['kept'], 37.5)
        self.assertEqual(step(1500, 1, 100.75)['phase'], 'weakening')
        self.assertEqual(step(1800, .5, 101)['phase'], 'exited')
        for last, t, price, expected in [(10, 10, 105, False), (0, 10, 105, None), (650, 650, 100, None)]:
            hits.clear()
            prior.clear()
            step(0, -.2, 100)
            entered = step(t, .7, price, last)
            self.assertIs(entered['base'], expected)
            self.assertEqual(entered['phase'], 'forming')
            self.assertEqual(step(t+601, .9, 107)['phase'], 'interrupted')

    def test_losing_leader_and_concentrated_positive_leader(self):
        for moves, expected in [([-4, -2, -1], 'resilient'), ([-3, 1, 9], 'narrow'),
                                ([1, 2, 5], 'rotation')]:
            ranked = {str(i): dict(relative=r) for i,r in enumerate(moves)}
            group = dict(key='ai', ids=list(ranked), now=moves[1], rank=1, prior=3,
                         ahead=sum(x>0 for x in moves))
            row = obs.sectors([group, dict(rank=None)], ranked)['ai']
            self.assertEqual(row['tag'], expected)
            self.assertEqual(row['without'], sum(moves[:2])/2)
            if expected=='resilient':
                self.assertIsNone(row['top'])
            if expected=='narrow':
                self.assertEqual(row['top'], 90)
            if expected=='rotation':
                group['prior'] = 1
                self.assertEqual(obs.sectors([group],ranked)['ai']['tag'], 'broad')

    def test_filtered_members_match_browser_and_each_period_has_its_own_coverage(self):
        source = (Path(__file__).parents[1]/'web/core.js').read_text()
        lists = re.findall(r'const (?:STABLECOINS|TOKENIZED) = new Set\(\[(.*?)\]\)',source)
        self.assertEqual(obs.EXCLUDED, set(re.findall("'([a-z0-9-]+)'", ','.join(lists))))
        rows = quotes(count=21)
        rows['tether'] = rows.pop('test-1')
        rows['test-2'][obs.WEEK] = None
        rows['bitcoin'][obs.PERIODS[0]] = -100
        point = obs.point(START, rows, 'bitcoin')
        self.assertEqual(point['filtered'], [None]*3)
        self.assertEqual(point['all'], [None,[16,20],None])

    def test_hourly_archive_excludes_gaps_and_keeps_last_closed_frame(self):
        for dt in (0, 240, 2*HOUR, 2*HOUR+300):
            data = snapshot(self.root,START+dt)['indicators']['research']
        readings = data['observatory']['points']
        self.assertEqual([x['at'] for x in readings], [rs.iso(START+240),rs.iso(START+2*HOUR+300)])
        self.assertEqual(data['radar']['market']['ahead'], readings[-1]['all'][1][0])
        self.assertEqual(len(snapshot(self.root,START+28*HOUR)['indicators']['research']['observatory']['points']),1)

    def test_only_identical_members_in_participation_and_measurable_failures(self):
        rows = quotes(count=22)
        for k,r in rows.items():
            r[obs.MOVE] = 0 if k=='bitcoin' else 1
        state = {}
        self.assertIsNone(obs.fragility(self.db,state,START,rows,{},None)['alert'])
        rows['replacement'] = rows.pop('test-21')
        for k in ('test-1','test-2','replacement'):
            rows[k][obs.MOVE] = -1
        rows['test-3'][obs.MOVE] = 100
        patterns = {k:dict(pattern='busyFlat' if k in ('test-4','test-5') else None) for k in rows}
        wave = dict(hits=[dict(status=s,start=rs.iso(START),last=rs.iso(START+(HOUR if s=='live' else 30)))
                          for s in ('live','interrupted','failed','failed')])
        f = obs.fragility(self.db,state,START+HOUR,rows,patterns,wave)
        self.assertEqual(f['decline'],dict(n=20,change=-10,at=rs.iso(START)))
        self.assertEqual(f['failures'],dict(n=3,lost=2))
        self.assertEqual(f['flags'],[True,True,None,True,True])
        self.assertTrue(f['alert'])
        f = obs.fragility(self.db,state,START+2*HOUR+601,rows,patterns,None)
        self.assertIsNone(f['alert'])
        self.assertIsNone(f['decline'])

    def test_correlation_uses_contiguous_returns_and_same_assets(self):
        for i in range(14):
            body = {k:[(i if i>=7 or k=='bitcoin' else -i),None] for k in quotes(count=21)}
            body['constant'] = [1,None]
            self.db.execute('INSERT INTO daily VALUES (?,?,?)',(i,START+i*DAY,json.dumps(body)))
        when = START+13*DAY
        r = obs.correlation_shift(self.db,when)
        self.assertEqual(r['n'],20)
        self.assertAlmostEqual(r['before'],-1)
        self.assertAlmostEqual(r['after'],1)
        self.assertIsNone(obs.correlation_shift(self.db,when-1))
        self.assertIsNone(obs.correlation_shift(self.db,when+DAY+601))
        self.db.execute('DELETE FROM daily WHERE day=6')
        self.assertIsNone(obs.correlation_shift(self.db,when))

    def test_fingerprints_require_nominal_us_and_current_btc(self):
        frame = rs.risk_frame(risk(START),START)
        rows = quotes()
        rows['test-5']['market_cap'] = 1e-320
        groups = obs.fingerprints(rows,'mixed',frame)
        self.assertNotIn('test-5', groups)
        self.assertEqual(groups['test-1'],'mixed/ahead/busy/moderate')
        self.assertEqual(obs.fingerprints(rows,'mixed',None),{})
        frame['indices']['us']['nominal'] = False
        self.assertEqual(obs.fingerprints(rows,'mixed',frame),{})
        frame['indices']['us']['nominal'] = True
        rows['bitcoin'][obs.MOVE] = -100
        self.assertEqual(obs.fingerprints(rows,'mixed',frame),{})

    def test_asset_context_frozen_at_detection_without_lookahead_or_overlap(self):
        state, log, key = {}, evidence(), 'test-1'
        def observe(seconds,price,tag='a',delay=0):
            t = START+seconds
            rows = {key:dict(current_price=price,last_updated=rs.iso(t-delay))}
            return obs.memory(self.db,state,log,t,rows,{key:tag})[key]['samples'][0]
        self.assertEqual(observe(0,100),[0,0])
        observe(300,125,'b')
        observe(600,100,'b')
        self.assertEqual(observe(HOUR,105,'a',1),[0,0])
        self.assertEqual(observe(HOUR+300,105,'b'),[0,0])
        row = obs.sample(self.db,'asset',key,'a',1)[0]
        self.assertAlmostEqual(row[0],5)
        self.assertAlmostEqual(row[3],-20)
        self.assertEqual(observe(2*HOUR+901,130,'b'),[0,1])
        self.assertEqual(observe(2*HOUR+902,130),[1,0])

    def test_ten_observations_and_eighty_percent_required_for_asset_statistics(self):
        key, log = 'test-2', evidence()
        def distribution():
            return obs.memory(self.db,{},log,START,quotes(),{key:'a'})[key]['samples'][0]
        for i in range(9):
            obs.record(self.db,log,'asset',key,'a',1,i,[i,None,None,-i])
        self.assertEqual(distribution(),[9,0])
        obs.record(self.db,log,'asset',key,'a',1,9,[9,None,None,-9])
        self.assertEqual(distribution(),[10,0,2.25,4.5,6.75,-9])
        for i in range(10,13):
            obs.record(self.db,log,'asset',key,'a',1,i,[None]*4)
        self.assertEqual(distribution(),[10,3])

    def test_alert_during_calm_window_starts_immediately_and_freezes_participants(self):
        state, log = {}, evidence()
        def step(dt, alert, n=21):
            rows = quotes(START+dt,count=n)
            for k,c in rows.items():
                c['current_price'] = 90 if dt>=DAY and k!='bitcoin' else 100
            return obs.stress_test(self.db,state,log,START+dt,rows,alert)
        step(0,False)
        step(60,True)
        step(300,True)
        self.assertEqual(len(state['stress']),4)
        self.assertEqual(state['stress']['alert:24']['start'],START+60)
        step(DAY,None,17)  # 16/20 original members, no BTC in the median.
        step(DAY+660,None,16)
        self.assertAlmostEqual(obs.sample(self.db,'stress','market','other',24)[0][0],-10)
        self.assertIsNone(obs.sample(self.db,'stress','market','alert',24)[0][0])
        self.assertEqual(len(log['settled']),2)

    def test_signal_regime_at_opening_no_retroactive_scores_and_ties_fail(self):
        state, log = {}, evidence()
        entry = {'recovering:24': {}}
        end = {'recovering:24': dict(start=START,results=dict(all=[1,0,1,-1]))}
        obs.record_signals(self.db,state,log,START,'bitcoin',{},entry)
        self.assertEqual({r['nextDue'] for r in obs.reliability(self.db,state)}, {rs.iso(START+DAY)})
        obs.record_signals(self.db,state,log,START+DAY,'broad',end,{})
        self.assertEqual({r['nextDue'] for r in obs.reliability(self.db,state)}, {None})
        obs.record_signals(self.db,state,log,START+2*DAY,'broad',end,{})
        self.assertEqual(len(log['settled']),1)
        self.assertEqual([r['regime'] for r in obs.reliability(self.db,state)],['bitcoin','all'])
        values = [[1,0,1,-1]]*10 + [[3,1,2,-1]]*10
        s = obs.score('recovering',24,'bitcoin',values)['stats']
        self.assertEqual((s['hits'],s['trend'],s['beats']),(10,[10,0],20))
        self.assertIsNone(obs.score('busyFlat',24,'bitcoin',values)['stats']['hits'])
        values[2] = [None]*4
        self.assertIsNone(obs.score('leading',24,'bitcoin',values)['stats']['trend'])
        self.assertEqual(obs.score('weakening',24,'broad',[[-2,1,-1,-3]]*10)['stats']['hits'],10)
        self.assertIsNone(obs.score('lagging',24,'mixed',values[:10])['stats'])

    def test_reversal_study_skips_legacy_crossings_and_invalid_controls(self):
        log, state = evidence(), dict(since=rs.iso(START))
        wave = dict(start=rs.iso(START-60),hits=[dict(id='test-1',status='live')])
        def advance(dt, phase):
            rows = quotes(START+dt)
            rows['test-10'][obs.WEEK] = None
            obs.reversal_study(self.db,state,log,START+dt,rows,{'test-1':dict(phase=phase)},
                               'broad',wave,rs.enter,rs.resolve)
        advance(0,'rolling')
        advance(10,'rolling')
        self.assertEqual(log['reversals'],{})
        advance(900,'confirmed')
        self.assertEqual(len(state['reversals']),4)
        self.assertNotIn('test-10',log['reversals']['confirmed:1']['test-1'])
        advance(900+HOUR,'confirmed')
        self.assertEqual(obs.sample(self.db,'signal','confirmed','broad',1),[(0,0,0,0)])
        self.assertNotIn('confirmed:1',state['reversals'])

    def test_public_validation_chain_and_immutable_results(self):
        def read(at):
            previous = dict(l0g=rs.risk_frame(risk(at),at),status={'l0g':dict(ok=True)})
            return snapshot(self.root,at,previous)
        first = read(START)
        second = read(START+HOUR)
        r = second['indicators']['research']
        self.assertEqual(rs.verify(self.db,first['indicators']['research']['hash'])[1],r['hash'])
        self.assertEqual(r['observatory']['memory']['test-1']['samples'][0],[1,0])
        def valid(d):
            return v.valid_indicators(d,second['status']['coingecko_markets'])
        self.assertTrue(valid(second['indicators']))
        for mutate in [
                lambda o:o['points'][-1].update(mode='bogus'),
                lambda o:o['points'][-1]['all'][1].__setitem__(0,0),
                lambda o:o['points'][0].update(at=rs.iso(START+HOUR)),
                lambda o:o.update(since=rs.iso(START+HOUR+1)),
                lambda o:o['study'][0].update(median=0),
                lambda o:o['fragility'].update(alert=True),
                lambda o:o['quality'].update(test={}),
                lambda o:o['memory']['test-1'].update(group='unverified'),
                lambda o:o['memory']['test-1']['samples'][0].extend([0,1,2,-1]),
                lambda o:o.update(reliability=[dict(kind='leading')])]:
            data = copy.deepcopy(second['indicators'])
            mutate(data['research']['observatory'])
            self.assertFalse(valid(data))
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute('UPDATE observation_results SET move=5')
        self.db.execute('DROP TRIGGER guard_observation_UPDATE')
        self.db.execute('UPDATE observation_results SET move=5')
        with self.assertRaisesRegex(ValueError,'differs'):
            rs.verify(self.db)

    def test_read_only_api_scopes_asset_and_horizon(self):
        previous = dict(l0g=rs.risk_frame(risk(START),START),status={'l0g':dict(ok=True)})
        data = snapshot(self.root,START,previous)['indicators']['research']
        with patch.object(mcp.Research,'snapshot',return_value=data):
            server = mcp.Research()
            current = server.query('orbit_research',{})['observatory']
            self.assertIn('fragility',current)
            self.assertNotIn('memory',current)
            stats = server.query('orbit_signal_stats',dict(hours=24))['observatory']['reliability']
            self.assertEqual({x['hours'] for x in stats},{24})
            entry = server.query('orbit_precedents',dict(asset='test-1',hours=168))['observatory']
            self.assertEqual(entry['memory'],dict(group=data['observatory']['memory']['test-1']['group'],
                                                   hours=168,n=0,missed=0))
            del data['observatory']
            self.assertNotIn('observatory',server.query('orbit_research',{}))

    def test_public_postflight_requires_two_advances_and_additive_block(self):
        snapshots = [snapshot(self.root,START+i) for i in [0,300,600]]
        with patch.object(check,'public',side_effect=[(json.dumps(d),{}) for d in snapshots]), \
                patch.object(check.time,'time',side_effect=[START+i for i in (0,300,600)]):
            out = check.verify(10,0,observatory=True)
        self.assertEqual(out['snapshot'],rs.iso(START+600))
        del out['indicators']['research']['observatory']
        self.assertTrue(v.valid_indicators(out['indicators'],out['status']['coingecko_markets']))
        with patch.object(check,'public',return_value=(json.dumps(out),{})), \
                patch.object(check.time,'time',return_value=START+600):
            with self.assertRaisesRegex(check.CollectionError,'observatory'):
                check.verify(0,0,observatory=True)
