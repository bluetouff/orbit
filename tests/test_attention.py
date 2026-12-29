"""Artificial posts and market observations. No provider, systemd or privileged calls."""
import argparse
import asyncio
import copy
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import orbit_research as rs
import orbit_stream as stream
import orbit_indicators as ind
from scripts.evaluate_tone import evaluate
from test_bluesky import event, NOW
from test_indicators import market
from test_builder import v

with patch.object(sys, 'path', [str(Path(__file__).parents[1]/'scripts'), *sys.path]):
    import deploy_social as deploy
    import verify_collection

HOUR = stream.HOUR


def bridge(at, authors=14):
    return dict(version=1, updated=at, end=stream.hour(at), progress=24, covered=True,
                assets={'ethereum': dict(authors=authors, previous=6, baseline=7, concentrated=False)})


def quotes(at, price=100, btc=100):
    return {key: dict(current_price=value, last_updated=rs.iso(at), **{rs.MOVE: 0})
            for key, value in (('bitcoin', btc), ('ethereum', price))}


class StreamTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bridge = self.root/'hour.json'
        self.stream = stream.Stream(self.root, self.bridge, NOW)

    def test_duplicates_edits_conflict_privacy_expiry(self):
        state = self.stream.state
        for seq, text, author in [(1,'BTC bullish','writer1'), (2,'BTC bullish','writer2'),
                                  (3,'BTC bearish','writer1'), (4,'BTC bearish','writer3')]:
            self.assertTrue(stream.ingest(state,event(seq,text,author,str(seq)),NOW+seq))
        self.assertFalse(stream.ingest(state,event(4),NOW+5))
        self.assertTrue(stream.ingest(state,event(5,author='writer3',key='4',operation='delete'),NOW+5))
        self.assertTrue(stream.ingest(state,event(6,author='writer2',key='2',operation='update'),NOW+6))
        self.assertFalse(stream.ingest(state,event(7),NOW+31))
        self.assertFalse(stream.ingest(state,event(8,time=rs.iso(NOW-1)),NOW))
        self.assertFalse(stream.ingest(state,'bad',NOW))
        self.stream.save(NOW+7)
        self.assertEqual(self.bridge.stat().st_mode & 0o777, 0o644)
        self.assertNotIn('writer',self.stream.path.read_text())
        self.assertNotIn('BTC bullish', self.stream.path.read_text())
        self.assertEqual(self.stream.path.stat().st_mode & 0o777,0o600)
        salt = state['window']['salt']
        self.stream.tick(NOW+HOUR)
        self.assertNotEqual(state['window']['salt'],salt)
        self.assertFalse(self.bridge.exists())
        self.assertNotIn(salt,self.stream.archive.read_text())
        self.assertNotIn('posts',self.stream.archive.read_text())
        h = self.stream.history[-1]
        self.assertFalse(h['covered'])
        self.assertEqual(h['assets']['BTC']['authors'],2)
        self.assertEqual(h['assets']['BTC']['mentions'],3)
        self.assertEqual(h['assets']['BTC']['largest'],2/3)
        self.assertEqual(h['assets']['BTC']['classified'],1)
        self.assertLess(h['active'],7)
        self.stream.tick(NOW+HOUR*(stream.KEEP+1))
        self.assertEqual(len(self.stream.history),1)
        self.assertGreater(self.stream.history[0]['end'],NOW+HOUR)

    def test_coverage_and_concentration(self):
        w = stream.window(NOW)
        w['active'] = HOUR*.9-1
        self.assertFalse(stream.close(w)['covered'])
        w['active'] += 1
        w['overflow'] = 1
        self.assertFalse(stream.close(w)['covered'])
        w['overflow'] = 0
        for i in range(16):
            w['posts'][str(i)] = [str(i),str(i%8),['BTC'],'neutral']
        row = stream.close(w)
        self.assertTrue(row['covered'])
        self.assertEqual(row['assets']['BTC']['classified'],8)
        history = [dict(row,end=NOW-i*HOUR) for i in range(24,-1,-1)]
        self.assertFalse(stream.handoff(history[1:],NOW)['assets'])
        result = stream.handoff(history,NOW)
        self.assertTrue(result['assets']['bitcoin']['concentrated'])
        self.assertEqual(set(result['assets']),{'bitcoin'})
        for field in ('votes','posts','classified','repeats','largest','received','salt','failures'):
            self.assertNotIn(field,json.dumps(result))
        history[-1]['covered'] = False
        self.assertFalse(stream.handoff(history,NOW)['assets'])
        history[-1]['covered'] = True
        history[0]['end'] = NOW-31*HOUR
        self.assertFalse(stream.handoff(history,NOW)['assets'])

    def test_restart_and_failover(self):
        stream.ingest(self.stream.state,event(21),NOW+1)
        self.stream.save(NOW+1)
        other = stream.Stream(self.root,self.bridge,NOW+10)
        self.assertEqual(other.state['cursor'],21)
        self.assertIsNone(other.state['last'])
        other.failover(NOW+11,'timeout')
        self.assertFalse(self.bridge.exists())
        self.assertEqual(other.state['host'],1)
        self.assertEqual(other.state['cursor'],0)
        self.assertTrue(stream.ingest(other.state,event(1),NOW+12))
        self.assertEqual(other.state['window']['active'],0)
        self.assertEqual(len(other.state['window']['posts']),1)

    def test_two_hosts_sanitize_failures_and_only_notify_after_valid_event(self):
        calls = []
        class Socket:
            subprotocol = 'xrpc.v1.json'
            async def __aenter__(self):
                if len(calls) == 1:
                    raise OSError('private details')
                return self
            async def __aexit__(self,*args):
                return False
            async def recv(self):
                if len(calls) == 2:
                    calls.append('read')
                    return event(1)
                raise asyncio.CancelledError()
        def connect(url,**kwargs):
            calls.append(url)
            return Socket()
        with patch.object(stream.pilot,'connector',return_value=connect), patch.object(stream,'notify') as notify, \
                patch.object(stream.time,'time',return_value=NOW),patch.object(stream.asyncio,'sleep'):
            with self.assertRaises(asyncio.CancelledError):
                asyncio.run(stream.collect(self.stream))
        self.assertEqual(calls[:2],list(stream.SERVERS))
        notify.assert_called_once_with(self.stream,ready=True)
        self.assertEqual(self.stream.state['window']['failures'],{'east.network':1})
        self.assertNotIn('private details',self.stream.path.read_text())

    def test_tone_abstention_and_blind_score(self):
        for text, expected in [('BTC uptrend','bullish'),('ETH en range','neutral'),
                               ('Je vends du Bitcoin','bearish'),('SOL bullish',None),
                               ('BTC bullish mais $ETH bearish','unknown'),('BTC pas haussier','unknown'),
                               ('BTC bullish?','unknown'),('Bitcoin bullish bearish','unknown')]:
            result = stream.classify(text)
            self.assertEqual(result[1] if result else None,expected)
        scores = evaluate([json.dumps(dict(text=text,label=label)) for text,label in [
            ('Bitcoin uptrend','bullish'),('BTC strong buy','unknown'),('ETH?','bearish')]])
        self.assertEqual(scores['classes']['bullish']['precision'],.5)
        self.assertIsNone(scores['classes']['bearish']['precision'])
        self.assertEqual(scores['coverage'],2/3)
        self.assertFalse(scores['public'])
        self.assertNotIn('Bitcoin',str(scores))
        for lines in ([],['{}'],['{"label":"x","text":"ignored"}']):
            with self.assertRaises(ValueError):
                evaluate(lines)


class AttentionTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.state = {}

    def test_six_signals_and_boundaries(self):
        item=bridge(NOW)['assets']['ethereum']
        for change,phase,expected in [(.5,None,'divergence'),(3,None,'overheat'),(2,None,'awakening'),
                                      (-.3,'recovering','recovery'),(-3,None,'awakening')]:
            self.assertEqual(rs.attention_kind(item,change,phase),expected)
        self.assertEqual(rs.attention_kind(dict(item,concentrated=True),4,'recovering'),'concentrated')
        self.assertEqual(rs.attention_kind(dict(item,authors=7,previous=14),.2,None),'cooling')
        self.assertIsNone(rs.attention_kind(dict(item,authors=7,previous=14),0,None))
        self.assertIsNone(rs.attention_kind(dict(item,authors=13),2,None))

    def test_handoff_age_and_malformed_source_never_break_market(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root/'hour.json'
            with patch.object(rs,'SOCIAL_PATH',path):
                path.write_text(json.dumps(bridge(NOW)))
                self.assertIsNotNone(rs.read_attention(NOW+150))
                self.assertIsNone(rs.read_attention(NOW+151))
                self.assertIsNone(rs.read_attention(NOW-1))
                for bad in (dict(bridge(NOW),assets={'other':{}}),dict(bridge(NOW),progress=False),
                            dict(bridge(NOW),votes=[]),dict(bridge(NOW),assets={'bitcoin':None}),
                            dict(bridge(NOW),covered=False),dict(bridge(NOW),end=NOW-1)):
                    path.write_text(json.dumps(bad))
                    self.assertIsNone(rs.read_attention(NOW))
                path.write_bytes(b'{'*5000)
                data = ind.update(root,market(NOW),rs.iso(NOW),True)
                self.assertNotIn('social',data['research'])
                path.write_text(json.dumps(bridge(NOW+300)))
                rows=market(NOW+300)
                rows[1]['id']='ethereum'
                data=ind.update(root,rows,rs.iso(NOW+300),True)
                self.assertIn('ethereum',data['research']['social']['hour']['signals'])
                status=dict(ok=True,policy='demo-250-v1',fetched_at=rs.iso(NOW+300))
                self.assertTrue(v.valid_indicators(data,status))
                for key in ('votes','posts','tone','salt','private'):
                    bad = copy.deepcopy(data)
                    bad['research']['social']['hour']['signals']['ethereum'][key]='private'
                    self.assertFalse(v.valid_indicators(bad,status))
                path.unlink()
                path.symlink_to(root/'other')
                self.assertIsNone(rs.read_attention(NOW))

    def observe(self,at,data,rows=None):
        with patch.object(rs,'read_attention',return_value=data):
            return rs.attention(self.db,self.state,at,rows or quotes(at),{})

    def test_no_backdating_repeated_episodes_or_early_quotes(self):
        initial, opened = self.observe(NOW,bridge(NOW),quotes(NOW-1))
        self.assertFalse(opened)
        self.assertEqual(initial['windows'],[])
        at=NOW+200
        data,opened=self.observe(at,bridge(at))
        self.assertEqual(opened,{'ethereum':'divergence'})
        self.assertEqual([x['hours'] for x in data['windows']],[1,24,168])
        self.assertFalse(self.observe(at+300,bridge(at+300))[1])
        due=at+HOUR
        data, opened=self.observe(due,bridge(due),quotes(due-1))
        self.assertFalse(opened)
        self.assertEqual(data['windows'][0]['pending'],1)
        data, _=self.observe(due+100,None,quotes(due+100,120,110))
        self.assertIsNone(data['hour'])
        self.assertEqual(data['windows'][0]['n'],1)
        self.assertNotIn('median',data['windows'][0])
        move,btc=self.db.execute('SELECT move,relative FROM attention WHERE hours=1').fetchone()
        self.assertAlmostEqual(move,20)
        self.assertAlmostEqual(btc,100*(120/110-1))
        late=at+24*HOUR+601
        data,opened=self.observe(late,bridge(late))
        self.assertFalse(opened)
        self.assertEqual(data['windows'][1]['missed'],1)
        data,_=self.observe(at+168*HOUR,None)
        self.assertEqual(data['windows'][2]['n'],1)
        self.assertEqual(self.observe(at+90*rs.DAY+1,None)[0]['windows'],[])

    def test_public_check_requires_hourly_handoff_on_both_advances(self):
        with tempfile.TemporaryDirectory() as tmp:
            responses = []
            for at in (NOW, NOW+300, NOW+600):
                rows = market(at)
                with patch.object(rs, 'read_attention', return_value=dict(bridge(at), assets={}, progress=0)):
                    report = ind.update(Path(tmp), rows, rs.iso(at), True)
                source = dict(ok=True, policy='demo-250-v1', fetched_at=rs.iso(at))
                responses.append(dict(snapshot=rs.iso(at), coins=rows, indicators=report,
                                      status={'coingecko_markets': source}))
            def check():
                with patch.object(verify_collection, 'public', side_effect=[(json.dumps(d).encode(), {}) for d in responses]), \
                        patch.object(verify_collection.time, 'time', side_effect=[NOW,NOW+300,NOW+600]), \
                        patch.object(verify_collection.time, 'sleep'), patch('builtins.print'):
                    return verify_collection.verify(social=True)
            self.assertEqual(check(), responses[-1])
            del responses[1]['indicators']['research']['social']
            with self.assertRaisesRegex(verify_collection.CollectionError, 'Bluesky'):
                check()

    def test_disclosure_thresholds_and_btc(self):
        for i in range(10):
            at=NOW+i*2*HOUR
            self.observe(at,bridge(at))
            data,_=self.observe(at+HOUR,None,quotes(at+HOUR,120,110))
        row=data['windows'][0]
        self.assertEqual(row['peers'],10)
        self.assertAlmostEqual(row['median'],20)
        self.assertTrue(v.valid_social(data,at+HOUR))
        for change in (dict(n=9),dict(missed=3),dict(hours=720),dict(kind='unknown'),dict(peers=11)):
            self.assertFalse(v.valid_social(dict(data,windows=[dict(row,**change)]),at+HOUR))
        self.db.execute('UPDATE attention SET relative=NULL,asset="bitcoin"')
        self.assertNotIn('btc',self.observe(at+HOUR,None)[0]['windows'][0])


class ActivationTests(unittest.TestCase):
    def test_no_mutating_preflight_or_unverified_market_deployment(self):
        args=argparse.Namespace(revision='a'*40,apply=False)
        with patch.object(deploy,'plan',return_value={}),patch.object(deploy,'verify_unit'), \
                patch.object(deploy.os,'geteuid',return_value=0),patch.object(deploy.release,'systemctl') as ctl, \
                patch.object(deploy.release,'property_value',return_value='inactive'), \
                patch.object(deploy.subprocess,'run') as command:
            deploy.run(args)
            ctl.assert_not_called()
            args.apply=True
            with self.assertRaises(ValueError):
                deploy.run(args)
            ctl.assert_any_call('stop',deploy.UNIT)
            ctl.assert_any_call('disable',deploy.UNIT)
            command.assert_not_called()

    def test_failed_release_does_not_stop_existing_service(self):
        args=argparse.Namespace(revision='a'*40,apply=True)
        props=dict(StatusText='Jetstream east hours=12 failures=0',ActiveState='active',UnitFileState='enabled')
        with patch.object(deploy,'plan',return_value={}),patch.object(deploy,'verify_unit'), \
                patch.object(deploy.os,'geteuid',return_value=0),patch.object(deploy.release,'systemctl') as ctl, \
                patch.object(deploy.release,'property_value',side_effect=lambda _,k:props[k]), \
                patch.object(deploy.subprocess,'run',side_effect=subprocess.CalledProcessError(1,'release')):
            with self.assertRaises(subprocess.CalledProcessError):
                deploy.run(args)
            ctl.assert_called_once_with('daemon-reload')
