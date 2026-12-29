"""Synthetic-only tests for Orbit Radar's dated, prospective observations."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import orbit_radar as radar
import orbit_research as rs
import orbit_indicators as ind
from test_builder import v
from test_research import check, snapshot, mcp
from test_indicators import START, DAY, market


class RadarTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_breadth_minimum_and_regime_priority(self):
        def read(btc, moves):
            rows = {str(i): {rs.MOVE: x} for i, x in enumerate(moves)}
            return radar.market(dict(rows, bitcoin={rs.MOVE: btc}))
        self.assertIsNone(read(0,[9]*19+[None]))
        self.assertIsNone(read(None,[9]*24))
        self.assertIsNone(read(-100,[9]*24))
        self.assertEqual(read(2,[-5]*16+[1]*4)['mode'],'stress')
        self.assertEqual(read(2,[1]*15+[3]*5)['mode'],'bitcoin')
        self.assertEqual(read(2,[1]*14+[3]*6)['mode'],'broad')
        split = read(0,[-3]*10+[2]*10)
        self.assertEqual((split['mode'],split['spread'],split['median']),('split',5,-.5))
        self.assertEqual(read(0,[0]*19+[1])['mode'],'mixed')

    def test_same_members_two_nonoverlapping_compound_windows_and_coverage(self):
        all_ids = [k for basket in radar.BASKETS.values() for k in basket]
        self.assertEqual(len(set(all_ids)),len(all_ids))
        rows = {'bitcoin': {radar.MOVE:10,radar.WEEK:20}}
        for name, n, first, last in [('ai',4,8,7),('defi',6,-8,2),('infra',3,4,-3),('rwa',2,2,9)]:
            for k in radar.BASKETS[name][:n]:
                rows[k] = {radar.MOVE: 110*(1+last/100)-100,radar.WEEK:120*(1+first/100)*(1+last/100)-100}
        def groups():
            ranks = rs.ranks(rows,{k:'neutral' for k in rows if k!='bitcoin'})
            return {r['key']:r for r in radar.sectors(rows,ranks)}
        baskets = groups()
        self.assertEqual(baskets['defi']['rank'],1)
        self.assertEqual(baskets['defi']['prior'],2)
        self.assertAlmostEqual(baskets['defi']['before'],-8)
        self.assertAlmostEqual(baskets['defi']['now'],2)
        self.assertEqual(baskets['defi']['ahead'],6)
        for k in ['ai','rwa']:
            self.assertIsNone(baskets[k]['rank'])
        for k in radar.BASKETS['infra'][:3]:
            rows[k]=rows['aave']
        self.assertEqual(groups()['infra']['rank'],1)
        self.assertEqual(groups()['defi']['rank'],1)

    def test_one_crossing_fixed_start_and_failed_within_one_hour(self):
        hits = {}
        def step(t, relative, price, btc, stamp=None):
            radar.step(hits,['a'],t,{'a':{'relative':relative}},
                       {'a':(t if stamp is None else stamp,price),'bitcoin':(t,btc)})
        step(0,.5,90,100)
        self.assertEqual(hits,{})
        step(10,.6,100,100)
        self.assertIsNone(hits['a']['change'])
        step(310,1,120,110)
        self.assertAlmostEqual(hits['a']['change'],100*(120/110-1))
        step(610,0,120,112,310)
        self.assertEqual(hits['a']['last'],310)
        for t in range(910,3610,300):
            step(t,2,111,100)
        step(3610,.5,104,100)
        step(3910,4,112,100)
        self.assertEqual(hits['a']['status'],'failed')
        self.assertEqual(hits['a']['last'],3610)
        self.assertAlmostEqual(hits['a']['change'],4)

    def test_late_exit_or_coverage_loss_never_called_false_start(self):
        for end,result in [(3601,'ended'),(4201,'interrupted'),(None,'interrupted')]:
            hits={}
            for t in range(0,3601,600):
                radar.step(hits,['a'],t,{'a':{'relative':1}},{'a':(t,2),'bitcoin':(t,4)})
            if end:
                radar.step(hits,['a'],end,{'a':{'relative':-1}},{'a':(end,1),'bitcoin':(end,4)})
            else:
                radar.step(hits,['a'],3800,{},{})
            self.assertEqual(hits['a']['status'],result)

    def test_existing_wave_replayed_from_old_inputs_only_and_interrupted(self):
        def run(t, change, absent=False):
            coins = market(START+t)
            for i,c in enumerate(coins):
                c[rs.MOVE] = 0 if i==0 else change if i==1 else -2
            if absent:
                del coins[1]
            return ind.update(self.root,coins,rs.iso(START+t),True)
        with patch.object(radar,'wave',return_value=None):
            run(0,-2)
            run(300,1)
        current=run(600,2)
        wave=current['research']['radar']['wave']
        self.assertEqual(wave['hits'][0]['start'],rs.iso(START+300))
        self.assertTrue(wave['thin'])
        self.assertEqual(wave['above'],1)
        self.assertTrue(v.valid_indicators(current,dict(ok=True,fetched_at=current['asOf'])))
        self.assertEqual(run(900,2,True)['research']['radar']['wave']['hits'][0]['status'],'interrupted')
        self.assertIsNone(run(1800,2)['research']['radar']['wave'])

    def test_daily_seal_and_hourly_cuts_do_not_backfill_or_use_later_quotes(self):
        first=snapshot(self.root)['indicators']['research']
        self.assertFalse(first['radar']['hours'])
        second=snapshot(self.root,START+3500)['indicators']['research']
        ind.record_gap(self.root,dict(attempted_at=rs.iso(START+3599),error='OSError'))
        now=snapshot(self.root,START+3600)['indicators']['research']
        hour=now['radar']['hours'][0]
        self.assertEqual(hour['hash'],second['hash'])
        self.assertIn('test-1',hour['active']['high-24h'])
        self.assertNotIn('inputs',hour)
        self.assertNotIn('bitcoin',sum(hour['active'].values(),[]))
        db=ind.private_store(self.root)
        self.addCleanup(db.close)
        self.assertEqual(radar.last_market(db, START, START, inclusive=True)['hash'],first['hash'])
        self.assertIsNone(radar.last_market(db, START, START))
        final=snapshot(self.root,START+DAY)['indicators']['research']
        closed=final['radar']['reports'][0]
        self.assertEqual(closed['close']['hash'],now['hash'])
        self.assertEqual(closed['hash'],final['seals'][0]['hash'])
        self.assertIn('3 relevés',closed['fr'])
        self.assertIn('1 collection failure',closed['en'])
        later=snapshot(self.root,START+DAY+900)['indicators']['research']
        self.assertEqual(closed,later['radar']['reports'][0])
        self.assertEqual(rs.verify(db,first['hash'])[1],later['hash'])

    def test_hourly_bubbles_use_only_archived_aligned_inputs(self):
        stamp = rs.iso(START)
        frame = dict(at=START, fields=['last_updated', radar.MOVE],
                     inputs={'bitcoin':[stamp,1], 'ethereum':[stamp,-2], 'old':[rs.iso(START-61),0],
                             'future':[rs.iso(START+1),3], 'missing':[stamp,None]},
                     universe=['bitcoin','ethereum','old','future','missing'],
                     radar={'wave':{'hits':[{'id':'ethereum','status':'live'}]}},
                     observatory={'quality':{'ethereum':{'phase':'confirmed'}}},
                     socialKinds={'ethereum':'awakening'}, symbols={'bitcoin':'btc','ethereum':'<bad>'})
        rows = radar.bubble_rows(frame)
        self.assertEqual(rows,[['bitcoin','btc',1,stamp,None,None],
                               ['ethereum',None,-2,stamp,'confirmed','awakening']])
        for bad in (dict(frame,fields=[]),dict(frame,inputs={}),
                    dict(frame,universe=['ethereum']),dict(frame,universe=['bitcoin'])):
            self.assertEqual(radar.bubble_rows(bad),[])
        frame['inputs']['bitcoin'][0]=rs.iso(START+1)
        self.assertEqual(radar.bubble_rows(frame),[])

    def test_hydrate_cached_hour_with_no_rewrite_or_invented_ticker(self):
        snapshot(self.root)
        current=snapshot(self.root,START+3600)
        first=current['indicators']['research']['radar']['hours'][0]
        self.assertEqual(len(first['bubbles']),24)
        self.assertEqual(first['bubbles'][1][:3],['test-1','t1',25])
        self.assertTrue(v.valid_indicators(current['indicators'],current['status']['coingecko_markets']))
        db=ind.private_store(self.root)
        self.addCleanup(db.close)
        state=json.loads(db.execute("SELECT body FROM meta WHERE name='research'").fetchone()[0])
        del state['report']['radar']['hours'][0]['bubbles']
        db.execute("UPDATE meta SET body=? WHERE name='research'",(rs.encode(state),))
        db.commit()
        nxt=snapshot(self.root,START+3900)
        self.assertEqual(first,nxt['indicators']['research']['radar']['hours'][0])
        self.assertNotIn('inputs',first)
        self.assertNotIn('symbols',first)
        rs.verify(db,first['hash'])
        for mutate in (lambda rows:rows.pop(0),lambda rows:rows.append(rows[1]),
                       lambda rows:rows.__delitem__(slice(1,None)),lambda rows:rows[1].__setitem__(0,None),
                       lambda rows:rows[1].append('extra'),lambda rows:rows[1].__setitem__(1,'<script>'),
                       lambda rows:rows[1].__setitem__(2,True),lambda rows:rows[1].__setitem__(3,rs.iso(START+1)),
                       lambda rows:rows[1].__setitem__(4,'other'),lambda rows:rows[1].__setitem__(5,'cooling')):
            data=copy.deepcopy(current)
            mutate(data['indicators']['research']['radar']['hours'][0]['bubbles'])
            self.assertFalse(v.valid_indicators(data['indicators'],data['status']['coingecko_markets']))

    def test_gap_only_day_has_no_fabricated_close(self):
        snapshot(self.root)
        ind.record_gap(self.root,dict(attempted_at=rs.iso(START+DAY),error='OSError'))
        out=snapshot(self.root,START+2*DAY)
        report=out['indicators']['research']['radar']['reports'][0]
        self.assertIsNone(report['close'])
        self.assertIn('0 market observations',report['en'])
        self.assertTrue(v.valid_indicators(out['indicators'],out['status']['coingecko_markets']))

    def test_pre_radar_ledger_is_explicitly_missing_new_measurements(self):
        frame=dict(at=START,seq=2,inputs={'a':[rs.iso(START),1],'b':[rs.iso(START+10),1]},
                   signals={'a':{'rotation':'leading'},'b':{'volume':'volume'},'c':{'volume':'volume'}})
        archive=radar.historical(frame,'0'*64)
        self.assertEqual(archive['active'],{'leading':['a']})
        self.assertIsNone(archive['wave'])
        self.assertIsNone(archive['market'])
        self.assertEqual(archive['sectors'],[])

    def test_invalid_archive_identifiers_seals_counts_dates_and_markdown_fail_closed(self):
        snapshot(self.root)
        current=snapshot(self.root,START+DAY)
        indicators=current['indicators']
        def valid(d):
            return v.valid_indicators(d,current['status']['coingecko_markets'])
        self.assertTrue(valid(indicators))
        for mutate in [
                lambda r:r['reports'][0].update(hash='a'*64),
                lambda r:r['preview'].update(fr='[lien](https://example.org)'),
                lambda r:r['hours'][0].update(at=rs.iso(START+DAY)),
                lambda r:r['hours'][0]['active'].update(volume=['<a>']),
                lambda r:r['sectors'][0].update(rank=True),
                lambda r:r['market'].update(up=True),
                lambda r:r['market'].update(mode='bogus'),
                lambda r:r.update(wave={}), lambda r:r.update(hours=[None])]:
            data=copy.deepcopy(indicators)
            mutate(data['research']['radar'])
            self.assertFalse(valid(data))
        del indicators['research']['observatory']
        del indicators['research']['radar']
        self.assertTrue(valid(indicators))
        with patch.object(check,'public',return_value=(json.dumps(current),{})),patch.object(check.time,'time',return_value=START+DAY):
            with self.assertRaisesRegex(check.CollectionError,'radar'):
                check.verify(0,0,radar=True)

    def test_mcp_daily_link_and_postflight(self):
        snapshots=[snapshot(self.root,START+i) for i in [0,DAY,DAY+300,DAY+600]]
        with patch.object(check,'public',side_effect=[(json.dumps(d),{}) for d in snapshots[1:]]),\
                patch.object(check.time,'time',side_effect=[START+DAY+i for i in (0,300,600)]):
            out=check.verify(10,0,radar=True)
        research=out['indicators']['research']
        with patch.object(mcp.Research,'snapshot',return_value=research):
            api=mcp.Research()
            day=api.query('orbit_daily_digest',{'day':'2026-01-01'})
            self.assertEqual(day['report']['hash'],day['digest']['hash'])
            self.assertEqual(day['url'],'https://orbit.l0g.fr/#report/2026-01-01')
            self.assertIn('market',api.query('orbit_research',{})['radar'])
