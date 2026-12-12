"""Synthetic-only prospective ledger, provider, pilot and public API tests."""
import copy
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

import orbit_research as rs
from orbit_indicators import private_store, update, iso, record_gap
from scripts import research_report as private
from test_builder import b, v
from test_indicators import market, START, DAY

ROOT = Path(__file__).parents[1]
with patch.object(sys, 'path', [str(ROOT/'scripts'), *sys.path]):
    import orbit_mcp as mcp
    import verify_collection as check


def risk(at):
    date = iso(at)
    return dict(version='2', generated=date, indices={key: dict(
        key=key, scale=100, value=45, tone='moderate', qualityStatus='nominal', sourceStatus='ok',
        observedAt=date, retrievedAt=date, sourcePublishedAt=date, timelinessStatus='fresh',
        fallbackUsed=key=='energie', private='do not expose') for key in rs.INSTRUMENTS})


def snapshot(db, at=START, previous=None):
    rows = market(at)
    stamp = iso(at)
    data = update(db,rows,stamp,True,previous)
    return dict(snapshot=stamp, indicators=data, coins=rows, status={
        'coingecko_markets': dict(ok=True, policy='demo-250-v1', fetched_at=stamp)})


class ResearchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def store(self):
        db = private_store(self.root)
        self.addCleanup(db.close)
        return db

    def test_before_rolling_deletion_legacy_preserved_no_invented_signal_or_secret(self):
        db = self.store()
        old = START-40*DAY
        db.execute('INSERT INTO entries VALUES(?,?)', (old,'{"bitcoin":10}'))
        db.execute('INSERT INTO events VALUES(?,?,?,?,?,?,?,?,?)', (old,'old','leading',1,old+DAY,None,None,None,None))
        db.execute("INSERT INTO meta VALUES('since', ?)", (json.dumps(old),))
        first = snapshot(self.root)
        data = first['indicators']
        self.assertEqual(data['since'],iso(old))
        self.assertEqual(data['research']['since'],iso(START))
        self.assertEqual(data,snapshot(self.root)['indicators'])
        self.assertFalse(db.execute('SELECT * FROM entries WHERE stamp=?',(old,)).fetchall())
        origin = json.loads(zlib.decompress(db.execute('SELECT body FROM ledger WHERE seq=1').fetchone()[0]))
        self.assertEqual(origin['legacy']['events'][0][0],old)
        self.assertEqual(origin['legacy']['entries'][0][0],old)
        self.assertNotIn('legacy',json.dumps(data))
        self.assertNotIn('initial',json.dumps(data))
        anchor = data['research']['hash']
        self.assertEqual(rs.verify(db,anchor),(2,anchor))
        record_gap(self.root,dict(attempted_at=iso(START+10),error='TimeoutError'))
        second = snapshot(self.root,START+DAY)['indicators']['research']
        self.assertEqual(second['sequence'],4)
        self.assertEqual(private.day_report(db,'2026-01-01')['frames']['gap'],1)
        self.assertEqual(second['seals'][0]['seq'],3)
        rs.verify(db,anchor)
        with self.assertRaises(ValueError):
            rs.verify(db,'a'*64)
        for statement in ('DELETE FROM ledger', 'UPDATE seals SET seq=3'):
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(statement)
        db.execute('DROP TRIGGER guard_ledger_UPDATE')
        db.execute("UPDATE ledger SET hash='corrupt' WHERE seq=2")
        with self.assertRaisesRegex(ValueError,'Broken ledger'):
            rs.verify(db)

    def test_failed_migration_rolls_back_before_deletion(self):
        db = self.store()
        db.execute("INSERT INTO entries VALUES(0,'{}')")
        with patch.object(rs,'track',side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                snapshot(self.root)
        self.assertIsNotNone(db.execute('SELECT body FROM entries WHERE stamp=0').fetchone())
        self.assertIsNone(db.execute("SELECT * FROM sqlite_master WHERE name='ledger'").fetchone())

    def test_risk_as_known_never_retroactively_attached(self):
        raw = risk(START)
        frame = rs.risk_frame(raw,START)
        self.assertNotIn('private', json.dumps(frame))
        self.assertFalse(frame['indices']['energie']['nominal'])
        for at in (START-1,START+1801):
            with self.assertRaises(ValueError):
                rs.risk_frame(raw,at)
        for key,value in [('sourcePublishedAt',iso(START+1)),('sourceStatus','failed'),('value',True),
                          ('value',101),('tone','<b>'),('timelinessStatus','stale')]:
            bad = copy.deepcopy(raw)
            bad['indices']['us'][key]=value
            self.assertNotIn('us',rs.risk_frame(bad,START)['indices'])
        prior = dict(l0g=frame,status={'l0g':{'ok':True}})
        self.assertIsNone(rs.context(prior,START-1)['macro'])
        self.assertIsNone(rs.context(prior,START+1801)['macro'])
        data = snapshot(self.root,START+1,prior)
        check.inspect(data,START+1)
        scopes = {r['scope'] for r in data['indicators']['research']['windows']}
        self.assertIn('us/moderate',scopes)
        self.assertNotIn('energie/moderate',scopes)
        with patch.object(b.time,'time',return_value=START),patch.object(b,'utc_now',return_value='2026-01-01T00:00:00Z'):
            with patch.object(b,'fetch',return_value=raw) as get:
                frame, status = b.risk_context({},get)
                get.assert_called_once_with('https://l0g.fr/api/v1/risk.json')
                b.risk_context(dict(l0g=frame,status={'l0g':status}),get)
                self.assertEqual(get.call_count,1)
            with patch.object(b,'fetch',side_effect=OSError('secret')) as fail:
                frame,status=b.risk_context({},fail)
                self.assertIsNone(frame)
                self.assertNotIn('secret',json.dumps(status))

    def test_rolling_rank_ties_and_first_reversals(self):
        rows = {c['id']:c for c in market()}
        rows['bitcoin'][rs.MOVE]=10
        ranked = rs.ranks(rows,{k:'lagging' for k in rows if k!='bitcoin'})
        self.assertAlmostEqual(ranked['test-2']['relative'],100*(100/110-1))
        self.assertEqual(ranked['test-2']['rank'],ranked['test-7']['rank'])
        state = {}
        ranked['test-1']['relative']=-1
        self.assertFalse(rs.rebound(state,START,ranked)['first'])
        ranked['test-1']['relative']=1
        recovered=rs.rebound(state,START+300,ranked)
        self.assertEqual(recovered['first'],['test-1'])
        ranked['test-2']['relative']=2
        self.assertEqual(rs.rebound(state,START+600,ranked),recovered)
        self.assertIsNone(rs.rebound(state,START+1201,ranked))

    def test_whole_market_windows_disjoint_controls_and_worst_observed_drawdown(self):
        snap=snapshot(self.root)
        db=self.store()
        active=json.loads(db.execute("SELECT body FROM meta WHERE name='research'").fetchone()[0])['pending']
        self.assertEqual({int(x.split(':')[1]) for x in active},set(rs.HOURS))
        peers=active['high-24h:1']['peers']['test-1']
        self.assertEqual(len(peers),5)
        self.assertNotIn('bitcoin',peers)
        self.assertNotIn('test-1',peers)
        for seconds,price in ((300,120),(600,90),(900,95),(3600,110)):
            rows = market(START+seconds)
            rows[1]['current_price']=price
            if seconds==300:
                rows[1][rs.MOVE]=0
            if seconds==3600:
                rows[0]['current_price']=103
                for c in rows:
                    if c['id'] in peers:
                        c['current_price']=102
            data=update(self.root,rows,iso(START+seconds),True)
        values=db.execute("SELECT move,btc,control,drawdown FROM results WHERE kind='high-24h' AND scope='all'").fetchall()
        self.assertEqual(len(values),1)
        for value,expected in zip(values[0],(10,3,2,-25)):
            self.assertAlmostEqual(value,expected)
        summary=next(w for w in data['research']['windows'] if w['kind']=='high-24h' and w['hours']==1 and w['scope']=='all')
        self.assertEqual(summary['n'],1)
        self.assertNotIn('median',summary)
        self.assertEqual(summary['grade'],'building')
        self.assertEqual(snap['indicators']['research']['windows'][0]['n'],0)

    def test_boundary_missing_price_and_late_quote_never_settle_early(self):
        snapshot(self.root)
        end=START+3600
        rows=market(end)
        rows[1]['last_updated']=iso(end-1)
        first=update(self.root,rows,iso(end),True)
        db=self.store()
        self.assertFalse(db.execute("SELECT 1 FROM results WHERE kind='high-24h'").fetchall())
        self.assertTrue(v.valid_indicators(first,dict(ok=True,fetched_at=iso(end))))
        snapshot(self.root,end+601)
        self.assertIsNone(db.execute("SELECT move FROM results WHERE kind='high-24h'").fetchone()[0])

    def test_thresholds_directional_grades_and_no_false_predictions(self):
        observations=[(1,2,3,-5)]*20
        def row(kind='leading', rows=observations):
            return rs.stats(kind,24,'all',rows,None)
        self.assertNotIn('wins',row(rows=observations[:9]))
        self.assertEqual(row(rows=observations[:10])['grade'],'descriptive')
        self.assertEqual(row()['grade'],'weakened')
        self.assertEqual(row()['recentFalse'],10)
        self.assertEqual(row('lagging')['falseSignals'],0)
        self.assertNotIn('falseSignals',row('volume'))
        self.assertEqual(row(rows=observations+[(None,)*4]*6)['grade'],'limited')
        self.assertEqual(row(rows=observations+[(None,)*4]*5)['grade'],'weakened')
        self.assertEqual(row(rows=observations[:10]+[(4,2,3,-5)]*10)['grade'],'descriptive')

    def test_validator_rejects_untrusted_data_and_small_sample_metrics(self):
        data=snapshot(self.root)
        source=data['status']['coingecko_markets']
        self.assertTrue(v.valid_indicators(data['indicators'],source))
        for bad in (dict(hash='wrong'),dict(version=True),dict(since=iso(START+30)),
                    dict(seals=[{}]),dict(inputs={}),dict(recovery=[]),dict(macro={'indices':{}}),
                    dict(windows=[dict(rs.stats('leading',24,'all',[],None),median=10)])):
            sample=copy.deepcopy(data['indicators'])
            sample['research'].update(bad)
            self.assertFalse(v.valid_indicators(sample,source))
        del data['indicators']['research']
        self.assertTrue(v.valid_indicators(data['indicators'],source))

    def test_private_baskets_need_seven_consecutive_days_and_no_double_counted_authors(self):
        snapshot(self.root)
        db=self.store()
        days=[]
        for i in range(9):
            item=dict(mentions=100 if i==7 else 25,authors=12,largest_author_share=.2,eligible=False,balance=1)
            days.append(dict(complete=True,covered=True,started_at=iso(START+i*DAY),ends_at=iso(START+(i+1)*DAY),
                             assets={k:item for k in private.ASSETS}))
        report=dict(started_at=iso(START),ends_at=iso(START+14*DAY),publication=False,days=days)
        results=private.narratives(db,report)['days']
        self.assertEqual(results[6]['baskets']['ai']['activity'],'unknown')
        self.assertEqual(results[7]['baskets']['defi']['activity'],'surge')
        self.assertEqual(results[8]['baskets']['defi']['activity'],'cooling')
        self.assertNotIn('authors',results[7]['baskets']['defi'])
        self.assertIsNone(results[7]['baskets']['ai']['assets']['TAO']['balance'])
        self.assertIsNone(results[7]['baskets']['ai']['assets']['TAO']['following_usd_pct'])
        days[5]['covered']=False
        self.assertFalse(private.narratives(db,report)['days'][7]['baseline'])
        with self.assertRaises(ValueError):
            private.narratives(db,dict(report,publication=True))

    def test_public_verification_needs_two_real_advances_and_consistent_hashes(self):
        samples=[snapshot(self.root,START+300*i) for i in range(3)]
        for fail in (False,True):
            clock=[START]
            def response(path):
                return json.dumps(samples[(clock[0]-START)//300]),{}
            def sleep(seconds):
                clock[0]+=seconds
            with patch.object(check,'public',side_effect=response), patch.object(check.time,'sleep',side_effect=sleep), \
                    patch.object(check.time,'time',side_effect=lambda:clock[0]):
                if fail:
                    samples[1]['indicators']['research']['hash']=samples[0]['indicators']['research']['hash']
                    with self.assertRaisesRegex(check.CollectionError,'sequence'):
                        check.verify(interval=300,research=True)
                else:
                    self.assertEqual(check.verify(interval=300,research=True),samples[-1])

    def test_mcp_two_protocols_readonly_tools_cache_and_outage(self):
        server=mcp.Research()
        def call(method, **params):
            return server.handle(dict(jsonrpc='2.0',id=1,method=method,params=params))
        self.assertEqual(call('initialize')['result']['protocolVersion'],mcp.LEGACY)
        self.assertEqual(len(call('tools/list')['result']['tools']),5)
        self.assertIn('error',call('server/discover'))
        meta={mcp.PREFIX+'protocolVersion':mcp.MODERN,mcp.PREFIX+'clientCapabilities':{}}
        info=call('server/discover',_meta=meta)['result']
        self.assertIn(mcp.MODERN,info['supportedVersions'])
        self.assertEqual(info['resultType'],'complete')
        self.assertIsNone(server.handle(dict(jsonrpc='2.0',method='notifications/initialized')))
        snap=snapshot(self.root)
        with patch.object(mcp,'public',return_value=(json.dumps(snap),{})) as public, patch.object(mcp.time,'time',return_value=START):
            for args in ({'url':'https://example.invalid'}, {'asset':'../x'}, {'asset':'bitcoin','extra':1}):
                self.assertIn('error',call('tools/call',name='orbit_resilience',arguments=args))
            public.assert_not_called()
            for name,args in [('orbit_research',{}),('orbit_signal_stats',{'hours':1}),
                              ('orbit_resilience',{'asset':'test-1'}),('orbit_daily_digest',{'day':'2026-01-01'}),
                              ('orbit_precedents',{'asset':'test-1','hours':24})]:
                reply=call('tools/call',name=name,arguments=args,_meta=meta)['result']
                self.assertFalse(reply['isError'])
                self.assertNotIn('current_price',json.dumps(reply))
            public.assert_called_once_with('/data.json')
        with patch.object(mcp,'public',side_effect=OSError('secret')):
            error=call('tools/call',name='orbit_research')['result']
            self.assertTrue(error['isError'])
            self.assertNotIn('secret',str(error))
        raw=subprocess.check_output([sys.executable,'scripts/orbit_mcp.py'],cwd=ROOT,
            input=b'bad\n{"method":"ping","id":9,"jsonrpc":"2.0"}\n')
        self.assertEqual([json.loads(s)['id'] for s in raw.splitlines()],[None,9])
