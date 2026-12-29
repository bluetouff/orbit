#!/usr/bin/env python3
import json
import math
import re
import sys
from datetime import datetime
from pathlib import Path


def market_max_age(status):
    # Fixed supported policies only; an arbitrary upstream TTL cannot extend it.
    return 420 if status.get('policy') == 'demo-250-v1' else 180


def demo_quotes_current(data, now):
    coins = data.get('coins') or []
    def current(coin):
        try:
            stamp = datetime.fromisoformat(coin['last_updated'].replace('Z', '+00:00'))
            return stamp.tzinfo is not None and -60 <= now - stamp.timestamp() <= 600
        except (KeyError, TypeError, ValueError, AttributeError):
            return False
    return (20 <= len(coins) <= 250
            and sum(current(c) for c in coins) >= math.ceil(len(coins) * 0.9)
            and any(c.get('id') == 'bitcoin' and current(c) for c in coins))

COIN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$", re.I | re.ASCII)
SYMBOL_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,19}$", re.I | re.ASCII)
REQUIRED_NUMS = ("current_price", "market_cap", "total_volume")
OPTIONAL_NUMS = (
    "ath",
    "circulating_supply",
    "low_24h",
    "high_24h",
)
PCT_NUMS = (
    "price_change_percentage_1h_in_currency",
    "price_change_percentage_24h_in_currency",
    "price_change_percentage_7d_in_currency",
    "price_change_percentage_30d_in_currency",
)


def is_num(v):
    return not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v)


def in_range(v, lo, hi):
    return is_num(v) and lo <= v <= hi


def clean_text(v, max_len):
    return isinstance(v, str) and v.strip() and len(v) <= max_len and not any(ord(ch) < 32 or ord(ch) == 127 for ch in v)


def fail(msg):
    print("snapshot invalid: " + msg, file=sys.stderr)
    return 1


def validate_global(g):
    if g is None:
        return None
    if not isinstance(g, dict):
        return "global is not an object"
    cap = ((g.get("total_market_cap") or {}).get("usd"))
    if cap is not None and (not is_num(cap) or cap < 0):
        return "global total_market_cap.usd is invalid"
    pct = g.get("market_cap_percentage") or {}
    for key in ("btc", "eth"):
        if pct.get(key) is not None and not in_range(pct[key], 0, 100):
            return f"global market_cap_percentage.{key} is invalid"
    chg = g.get("market_cap_change_percentage_24h_usd")
    if chg is not None and not in_range(chg, -100, 100):
        return "global market_cap_change_percentage_24h_usd is invalid"
    return None


def validate_macro(m):
    if m is None:
        return None
    if not isinstance(m, dict):
        return "macro is not an object"
    for key in ("us10y", "usd"):
        item = m.get(key)
        if item is None:
            continue
        if not isinstance(item, dict):
            return f"macro {key} is not an object"
        if not in_range(item.get("value"), -100000, 100000):
            return f"macro {key}.value is invalid"
        if item.get("change") is not None and not in_range(item["change"], -100000, 100000):
            return f"macro {key}.change is invalid"
        if item.get("date") is not None and not clean_text(item["date"], 16):
            return f"macro {key}.date is invalid"
    return None


VOTE_IDS = {'bitcoin', 'ethereum', 'solana', 'chainlink', 'bittensor'}


def valid_context(data):
    """The two optional feeds may be absent on older releases or during failures."""
    try:
        index = data.get('fear_greed')
        if index is not None:
            value = index['value']
            observed = datetime.strptime(index['observed_at'], '%Y-%m-%dT%H:%M:%SZ')
            if (type(value) is not int or not 0 <= value <= 100
                    or index['label'] not in ('Extreme Fear', 'Fear', 'Neutral', 'Greed', 'Extreme Greed')
                    or observed > datetime.strptime(data['snapshot'], '%Y-%m-%dT%H:%M:%SZ')):
                return False
            for key in ('change_7d', 'change_30d'):
                change = index.get(key)
                if change is not None and (type(change) is not int or not 0 <= value - change <= 100):
                    return False
        votes = data.get('votes', {})
        if not isinstance(votes, dict) or set(votes) - VOTE_IDS:
            return False
        for row in votes.values():
            if not isinstance(row, dict) or type(row.get('ok')) is not bool:
                return False
            if row['ok']:
                fetched = datetime.strptime(row['fetched_at'], '%Y-%m-%dT%H:%M:%SZ')
                if (fetched > datetime.strptime(data['snapshot'], '%Y-%m-%dT%H:%M:%SZ')
                        or not all(in_range(row[k], 0, 100) for k in ('up', 'down'))
                        or abs(row['up'] + row['down'] - 100) > .010001):
                    return False
            elif 'up' in row or 'down' in row:
                return False
    except (TypeError, ValueError, KeyError, OverflowError):
        return False
    return True


def is_crypto(coin):
    # Reject legacy cached tokens as well as explicit non-crypto instruments.
    return (isinstance(coin, dict) and coin.get('asset_type', 'crypto') == 'crypto'
            and coin.get('price_source') != 'kraken'
            and not re.search(r'(?:^kraken-|xstocks?$)', str(coin.get('id', '')), re.I)
            and not re.search(r'\bxstocks?\b', str(coin.get('name', '')), re.I))


def valid_pending(row, since, observed):
    examples = row['examples']
    if not isinstance(examples, list) or len(examples) > min(3, row['pending']):
        return False
    if not row['pending']:
        return row['nextDue'] is None
    period = row['horizon'] * 86400
    ids = set()
    try:
        deadline = datetime.fromisoformat(row['nextDue'].replace('Z', '+00:00'))
        if not (0 < (deadline-observed).total_seconds() <= period and (deadline-since).total_seconds() >= period):
            return False
        for item in examples:
            if not isinstance(item, dict) or set(item) != {'id', 'since', 'change'}:
                return False
            key = item['id']
            if not isinstance(key, str) or not COIN_ID_RE.fullmatch(key) or key == 'bitcoin' or key in ids:
                return False
            ids.add(key)
            start = datetime.fromisoformat(item['since'].replace('Z', '+00:00'))
            if not since <= start <= observed or (deadline-start).total_seconds() > period:
                return False
            if item['change'] is not None and ((observed-start).total_seconds() <= 120
                                               or not in_range(item['change'], -100, 100000)):
                return False
    except (TypeError, AttributeError, ValueError, OverflowError):
        return False
    return True


INSTRUMENTS = {'us', 'eu', 'yen', 'energie', 'debt'}
TONES = {'calm', 'moderate', 'elevated', 'stress', 'crisis'}
HASH = re.compile('[a-f0-9]{64}')


def utc_seconds(value):
    date = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if date.tzinfo is None or date.utcoffset().total_seconds() != 0:
        raise ValueError('UTC timestamp required')
    return date.timestamp()


def valid_risk(frame, at):
    if frame is None:
        return True
    if not isinstance(frame, dict) or set(frame) != {'generated', 'received', 'indices'}:
        return False
    generated, received = utc_seconds(frame['generated']), utc_seconds(frame['received'])
    if not generated <= received <= at or at-generated > 1800:
        return False
    rows = frame['indices']
    if not isinstance(rows, dict) or not rows or set(rows)-INSTRUMENTS:
        return False
    for item in rows.values():
        if (not isinstance(item, dict)
                or set(item) != {'value','tone','nominal','observed','retrieved','published'}
                or type(item['nominal']) is not bool or item['tone'] not in TONES
                or not in_range(item['value'], 0, 100)
                or utc_seconds(item['observed']) > generated
                or not utc_seconds(item['published']) <= utc_seconds(item['retrieved']) <= generated):
            return False
    return True


def count_between(n, lo=0, hi=1000):
    return type(n) is int and lo <= n <= hi


def radar_ids(ids):
    return (isinstance(ids, list) and len(ids) <= 1000 and len(set(ids)) == len(ids)
            and all(key != 'bitcoin' and COIN_ID_RE.fullmatch(key) for key in ids))


def radar_snapshot(data, historical=False):
    m = data['market']
    if m is not None and (set(m) != {'mode','n','up','down','ahead','median','spread','btc'}
            or m['mode'] not in ('stress','bitcoin','broad','split','mixed')
            or not count_between(m['n'],20) or m['up'] + m['down'] > m['n']
            or not all(count_between(m[k],0,m['n']) for k in ('up','down','ahead'))
            or not in_range(m['spread'],0,100100) or not in_range(m['median'],-100,100000)
            or not in_range(m['btc'],-100,100000)):
        return False
    sizes = dict(ai=7, defi=10, l1=9, l2=6, rwa=4, infra=4, memes=8)
    groups = data['sectors']
    if historical and groups == []:
        return m is None and data['wave'] is None
    if not isinstance(groups, list) or len(groups) != len(sizes):
        return False
    members = set()
    for item in groups:
        ids = item['ids']
        if (set(item) != {'key','size','ids','now','before','ahead','rank','prior'}
                or item['size'] != sizes.pop(item['key']) or not count_between(item['size'])
                or not radar_ids(ids) or members.intersection(ids) or len(ids) > item['size']):
            return False
        members.update(ids)
        if len(ids) < 3 or len(ids)*5 < item['size']*3:
            if any(item[k] is not None for k in ('now','before','ahead','rank','prior')):
                return False
        elif (not count_between(item['ahead'],0,len(ids)) or
              any(not is_num(item[k]) or item[k] < -100 for k in ('now','before'))):
            return False
    available = [item for item in groups if item['now'] is not None]
    for item in available:
        for period, rank in (('now','rank'),('before','prior')):
            if (not count_between(item[rank],1,len(available))
                    or item[rank] != 1+sum(other[period] > item[period] for other in available)):
                return False
    return True


def radar_pool(wave):
    return (count_between(wave['size'],12) and count_between(wave['covered'],0,wave['size'])
            and count_between(wave['above'],0,wave['covered']))


def valid_bubbles(frame):
    rows = frame.get('bubbles', [])
    if not isinstance(rows, list) or len(rows) > 100:
        return False
    if not rows:
        return True
    if len(rows) < 2 or not frame['market'] or frame['market']['btc'] <= -100:
        return False
    seen = {}
    for row in rows:
        if not isinstance(row, list) or len(row) != 6:
            return False
        key, symbol, value, stamp, reversal, social = row
        at = utc_seconds(stamp)
        if (not isinstance(key, str) or not COIN_ID_RE.fullmatch(key) or key in seen
                or symbol is not None and (not isinstance(symbol, str) or not SYMBOL_RE.fullmatch(symbol))
                or not is_num(value) or value < -100 or not 0 <= utc_seconds(frame['at'])-at <= 600
                or reversal not in (None, 'failed', 'confirmed', 'weakening')
                or social not in (None, 'concentrated','cooling','awakening','recovery','overheat','divergence')
                or social and key not in SOCIAL_IDS
                or key == 'bitcoin' and (reversal or value != frame['market']['btc'] or social == 'recovery')):
            return False
        seen[key] = at
    return 'bitcoin' in seen and all(abs(stamp-seen['bitcoin']) <= 60 for stamp in seen.values())


def valid_radar(data, at, kinds, research):
    if (set(data) != {'version','market','sectors','wave','hours','reports','preview'}
            or not count_between(data['version'],1,1) or not radar_snapshot(data)):
        return False
    wave, pool = data['wave'], research['recovery']
    if (wave is None) != (pool is None):
        return False
    if wave is not None:
        if (set(wave) != {'start','size','covered','above','thin','hits'} or not radar_pool(wave)
                or wave['size'] != pool['total'] or wave['start'] != pool['start']
                or not isinstance(wave['hits'],list) or len(wave['hits']) > wave['size']
                or not radar_ids([hit['id'] for hit in wave['hits']])):
            return False
        expected = (10*wave['above'] < wave['covered']
                    if wave['above'] and wave['covered']*5 >= 4*wave['size'] else None)
        if wave['thin'] is not expected:
            return False
        for hit in wave['hits']:
            start, end = utc_seconds(hit['start']), utc_seconds(hit['last'])
            if (set(hit) != {'id','start','last','change','status'}
                    or hit['status'] not in ('live','interrupted','failed','ended')
                    or not utc_seconds(wave['start']) < start <= end <= at
                    or (hit['status']=='live' and at-end>600)
                    or (hit['status']=='failed' and not 0 < end-start <= 3600)
                    or (hit['status']=='ended' and end-start <= 3600)
                    or (hit['change'] is not None and (end==start or not in_range(hit['change'],-100,100000)))):
                return False

    def valid_frame(frame, hourly=False):
        if (set(frame) - ({'bubbles'} if hourly else set()) != {'at','seq','hash','active','market','sectors','wave'}
                or not count_between(frame['seq'],1,research['sequence']-1) or not HASH.fullmatch(frame['hash'])
                or not utc_seconds(research['since']) <= utc_seconds(frame['at']) < at
                or not isinstance(frame['active'],dict) or set(frame['active'])-kinds
                or not all(radar_ids(v) for v in frame['active'].values()) or not radar_snapshot(frame, True)):
            return False
        w = frame['wave']
        return w is None or (set(w) == {'size','covered','above','crossed','failed'} and radar_pool(w)
                and count_between(w['crossed'],0,w['size']) and count_between(w['failed'],0,w['crossed']))

    def valid_text(item):
        return all(clean_text(item[k],1000) and re.fullmatch(r"[\w .,:·%’\-]+",item[k]) for k in ('en','fr'))

    if (set(data['preview']) != {'fr','en'} or not valid_text(data['preview'])
            or not isinstance(data['hours'],list) or len(data['hours']) > 24
            or not isinstance(data['reports'],list) or len(data['reports']) != min(len(research['seals']),30)):
        return False
    last = at//3600
    for frame in data['hours']:
        hour = utc_seconds(frame['at'])//3600
        if not at//3600-24 <= hour < last or not valid_frame(frame, True) or not valid_bubbles(frame):
            return False
        last = hour
    for report, seal in zip(data['reports'],research['seals']):
        close = report['close']
        if (set(report) != {'day','hash','close','fr','en'} or not valid_text(report)
                or report['day'] != seal['day'] or report['hash'] != seal['hash']
                or (close is None) != (seal['collections']==0)
                or (close is not None and (not valid_frame(close) or close['at'][:10] != seal['day']
                                           or close['seq'] > seal['seq']))):
            return False
    return True


REGIMES = {'broad','bitcoin','split','stress','mixed'}


def measured(n, missed):
    return count_between(n,0,90) and count_between(missed,0,90-n) and n>=10 and n>=4*missed


def valid_fragility(f, at):
    if set(f) != {'flags','alert','concentration','decline','correlation','stalled','failures'}:
        return False
    gain, drop, corr, stalled, failed = (f[k] for k in ('concentration','decline','correlation','stalled','failures'))
    if gain is not None and (set(gain)!={'share','n','total'} or not count_between(gain['total'],20)
            or not count_between(gain['n']) or gain['n']!=math.ceil(gain['total']/10)
            or not in_range(gain['share'],0,100)):
        return False
    if drop is not None and (set(drop)!={'n','at','change'} or not count_between(drop['n'],20)
            or not in_range(drop['change'],-100,100) or not 3600<=at-utc_seconds(drop['at'])<=4200):
        return False
    if corr is not None and (set(corr)!={'n','before','after','at'} or not count_between(corr['n'],20)
            or not 0<=at-utc_seconds(corr['at'])<=87000 or not in_range(corr['before'],-1,1)
            or not in_range(corr['after'],-1,1)):
        return False
    for row,key,minimum in ((stalled,'busy',20),(failed,'lost',1)):
        if row is not None and (set(row)!={key,'n'} or not count_between(row['n'],minimum)
                or not count_between(row[key],0,row['n'])):
            return False
    flags = [gain and gain['share']>=60,drop and drop['change']<=-10,
             corr and corr['after']-corr['before']>=.15,stalled and stalled['busy']>=2,
             2*failed['lost']>=failed['n'] if failed and failed['n']>=3 else None]
    alert = flags.count(True)>=3 if flags.count(None)<=1 else None
    return (isinstance(f['flags'],list) and len(f['flags'])==5 and all(a is b for a,b in zip(flags,f['flags']))
            and f['alert'] is alert)


def valid_observatory(research, at, kinds):
    obs, radar = research['observatory'], research['radar']
    if (set(obs)!={'version','since','points','sectors','quality','memory','fragility','study','reliability'}
            or not count_between(obs['version'],1,1)
            or not utc_seconds(research['since'])<=utc_seconds(obs['since'])<=at
            or not valid_fragility(obs['fragility'], at)):
        return False
    hits = {h['id']:h for h in (radar['wave'] or {}).get('hits',[])}
    if not isinstance(obs['quality'],dict) or set(obs['quality'])!=set(hits):
        return False
    for key,q in obs['quality'].items():
        h = hits[key]
        if (set(q)!={'phase','base','peak','kept'} or q['phase'] not in
                ('confirmed','forming','rolling','weakening','interrupted','exited')
                or (q['base'] is not None and type(q['base']) is not bool)
                or not in_range(q['peak'],max(h['change'] or 0,0),100000)
                or (q['kept'] is None)!=(q['peak']==0 or h['change'] is None)
                or (q['kept'] is not None and not in_range(q['kept'],0,100))
                or (q['phase']=='interrupted')!=(h['status']=='interrupted')
                or (q['phase']=='exited')!=(h['status'] in ('failed','ended'))):
            return False
    covered = {s['key'] for s in radar['sectors'] if s['rank'] is not None}
    if not isinstance(obs['sectors'],dict) or set(obs['sectors'])!=covered:
        return False
    for s in obs['sectors'].values():
        if (set(s)!={'tag','top','without'} or s['tag'] not in ('resilient','behind','broad','rotation','narrow')
                or (s['top'] is not None and not in_range(s['top'],0,100))
                or not is_num(s['without']) or s['without']< -100):
            return False
    points = obs['points']
    if not isinstance(points,list) or not 1<=len(points)<=25 or points[-1]['at']!=research['observed']:
        return False
    previous = at//3600-25
    for p in points:
        instant = utc_seconds(p['at'])
        if (set(p)!={'at','mode','all','filtered'} or p['mode'] not in REGIMES|{None}
                or not previous<instant//3600<=at//3600 or instant<utc_seconds(research['since'])):
            return False
        previous = instant//3600
        for group in ('all','filtered'):
            if not isinstance(p[group],list) or len(p[group])!=3:
                return False
            for pair in p[group]:
                if pair is not None and (not isinstance(pair,list) or len(pair)!=2
                        or not count_between(pair[1],20) or not count_between(pair[0],0,pair[1])):
                    return False
    benchmark = radar['market']
    if (points[-1]['mode'] != (benchmark and benchmark['mode']) or
            points[-1]['all'][1] != (benchmark and [benchmark['ahead'],benchmark['n']])):
        return False
    memory = obs['memory']
    if not isinstance(memory,dict) or len(memory)>1000:
        return False
    for key,item in memory.items():
        if (not COIN_ID_RE.fullmatch(key) or set(item)!={'group','samples'}
                or not isinstance(item['samples'],list) or len(item['samples'])!=4):
            return False
        mode,strength,band,tone = item['group'].split('/')
        if (mode not in REGIMES or mode!=points[-1]['mode'] or strength not in ('ahead','behind','flat')
                or band not in ('busy','usual','quiet') or tone not in TONES):
            return False
        for row in item['samples']:
            if (not isinstance(row,list) or len(row) not in (2,6) or not count_between(row[0],0,90)
                    or not count_between(row[1],0,90-row[0]) or (len(row)==6)!=measured(*row[:2])):
                return False
            if len(row)==6 and (not all(in_range(x,-100,100000) for x in row[2:5])
                    or not row[2]<=row[3]<=row[4] or not in_range(row[5],-100,0)):
                return False
    for section,limit in (('study',4),('reliability',700)):
        if not isinstance(obs[section],list) or len(obs[section])>limit:
            return False
        seen = set()
        for row in obs[section]:
            h,n,missed = row['hours'],row['n'],row['missed']
            if (not count_between(n,0,90) or not count_between(missed,0,90-n) or type(h) is not int):
                return False
            ready = measured(n,missed)
            if section=='study':
                if (set(row)!={'hours','tag','n','missed','down','median'} or h not in (24,168)
                        or row['tag'] not in ('alert','other')
                        or (ready and (not count_between(row['down'],0,n) or not in_range(row['median'],-100,100000)))
                        or (not ready and (row['down'] is not None or row['median'] is not None))):
                    return False
                seen.add((h,row['tag']))
                continue
            kind,regime,stats = row['kind'],row['regime'],row['stats']
            extra = {'crossing','confirmed','rolling','weakening'}
            if (set(row)!={'kind','regime','hours','n','missed','stats','nextDue'} or kind not in kinds|extra
                    or regime not in REGIMES|{'all','unknown'} or h not in (1,24,168,720)
                    or (stats is not None)!=ready):
                return False
            if row['nextDue'] is not None:
                due = utc_seconds(row['nextDue'])
                if due < at-600 or not utc_seconds(obs['since'])<=due-3600*h<=at:
                    return False
            elif not n+missed:
                return False
            seen.add((h,kind,regime))
            if not ready:
                continue
            direction = kind in extra|{'leading','recovering','lagging','fading'}
            if (set(stats)!={'move','btc','peer','edge','beats','hits','trend'}
                    or not all(in_range(stats[k],-100,100000) for k in ('move','btc','peer'))
                    or not in_range(stats['edge'],-100100,100100) or not count_between(stats['beats'],0,n)
                    or (direction and not count_between(stats['hits'],0,n))
                    or (not direction and stats['hits'] is not None)):
                return False
            trend = stats['trend']
            if trend is not None and (not direction or n<20 or not isinstance(trend,list)
                    or len(trend)!=2 or not all(count_between(x,0,10) for x in trend)):
                return False
        if len(seen)!=len(obs[section]) or (section=='study' and len(seen)!=4):
            return False
    return True


SOCIAL_IDS = {'bitcoin','ethereum','solana','chainlink','bittensor','ripple','dogecoin','cardano','aave','uniswap'}


def valid_social(data, at):
    kinds = {'awakening','recovery','overheat','cooling','concentrated','divergence'}
    ids = SOCIAL_IDS
    if (set(data) != {'version','hour','windows'} or not count_between(data['version'], 1, 1)
            or not isinstance(data['windows'], list) or len(data['windows']) > 18):
        return False
    hour = data['hour']
    if hour is not None:
        if (set(hour) != {'end','covered','progress','signals'} or utc_seconds(hour['end']) != at//3600*3600
                or type(hour['covered']) is not bool or not count_between(hour['progress'], 0, 24)
                or not isinstance(hour['signals'], dict) or set(hour['signals']) - ids
                or (hour['signals'] and (not hour['covered'] or hour['progress'] < 24))):
            return False
        for key, item in hour['signals'].items():
            if (set(item) != {'kind','authors','baseline'} or item['kind'] not in kinds
                    or not count_between(item['authors'], 5, 20000) or not in_range(item['baseline'], 5, 20000)
                    or item['baseline']*2 % 1 or (key == 'bitcoin' and item['kind'] == 'recovery')):
                return False
            if item['kind'] == 'cooling':
                if item['authors'] > item['baseline']:
                    return False
            elif item['kind'] != 'concentrated' and item['authors'] < 2*item['baseline']:
                return False
    seen = set()
    for item in data['windows']:
        key = item['kind'], item['hours']
        fields = {'kind','hours','n','missed','pending'}
        if (key in seen or key[0] not in kinds or type(key[1]) is not int or key[1] not in (1,24,168)
                or any(not count_between(item[k], 0, 21610) for k in ('n','missed','pending'))
                or not 1 <= item['n']+item['missed']+item['pending'] <= 21610):
            return False
        seen.add(key)
        if item['n'] >= max(10, 4*item['missed']):
            fields.add('median')
            if not is_num(item['median']) or item['median'] < -100:
                return False
            if 'btc' in item:
                fields.update(('btc','peers'))
                if (not is_num(item['btc']) or item['btc'] < -100
                        or not count_between(item['peers'], 10, item['n'])):
                    return False
        if set(item) != fields:
            return False
    return True


def valid_research(data, fetched, kinds):
    try:
        if (not isinstance(data, dict) or set(data) - {'radar','observatory','social'} != {
                'version','since','observed','hash','sequence','ranks','seals','macro','recovery','windows'}
                or type(data['version']) is not int or data['version'] != 1
                or type(data['sequence']) is not int or data['sequence'] < 2 or not HASH.fullmatch(data['hash'])):
            return False
        since, at = utc_seconds(data['since']), utc_seconds(data['observed'])
        if since > at or not 0 <= fetched-at <= 600 or not valid_risk(data['macro'], at):
            return False
        if not isinstance(data['seals'], list) or len(data['seals']) > 90:
            return False
        last, seq = data['observed'][:10], data['sequence']
        for seal in data['seals']:
            day = datetime.strptime(seal['day'], '%Y-%m-%d').date().isoformat()
            if (set(seal) != {'day','seq','hash','collections','gaps','events'} or not HASH.fullmatch(seal['hash'])
                    or not isinstance(seal['events'], dict) or set(seal['events'])-kinds
                    or any(type(n) is not int or n < 0 for n in (seal['collections'],seal['gaps'],*seal['events'].values()))
                    or type(seal['seq']) is not int or not 0 < seal['seq'] < seq or day >= last):
                return False
            last, seq = day, seal['seq']
        ranks = data['ranks']
        if not isinstance(ranks, dict) or len(ranks) > 1000:
            return False
        for key, item in ranks.items():
            if (not COIN_ID_RE.fullmatch(key) or key == 'bitcoin'
                    or set(item) != {'phase','rank','total','relative'}
                    or item['phase'] not in ('leading','recovering','lagging','fading','neutral')
                    or any(type(item[k]) is not int for k in ('rank','total'))
                    or not 1 <= item['rank'] <= item['total'] <= len(ranks)
                    or not is_num(item['relative']) or item['relative'] < -100):
                return False
        pool = data['recovery']
        if pool is not None:
            start = utc_seconds(pool['start'])
            if (set(pool) != {'first','start','total','recovered'} or not since <= start <= at
                    or at-start > 86400 or type(pool['total']) is not int or not 12 <= pool['total'] <= 1000
                    or not isinstance(pool['first'], list) or len(set(pool['first'])) != len(pool['first'])
                    or len(pool['first']) > pool['total']
                    or any(not COIN_ID_RE.fullmatch(k) or k == 'bitcoin' for k in pool['first'])
                    or bool(pool['first']) != (pool['recovered'] is not None)
                    or (pool['first'] and not start < utc_seconds(pool['recovered']) <= at)):
                return False
        if 'radar' in data and not valid_radar(data['radar'], at, kinds, data):
            return False
        if 'social' in data and not valid_social(data['social'], at):
            return False
        if 'observatory' in data and not valid_observatory(data, at, kinds):
            return False
        if not isinstance(data['windows'], list) or len(data['windows']) > 700:
            return False
        seen = set()
        scopes = {'all','top','middle','bottom'}
        scopes.update(k+'/'+r['tone'] for k, r in (data['macro'] or {}).get('indices', {}).items() if r['nominal'])
        for row in data['windows']:
            base = {'kind','hours','scope','n','missed','nextDue','grade'}
            kind, hours, scope = key = row['kind'], row['hours'], row['scope']
            if (key in seen or kind not in kinds or type(hours) is not int or hours not in (1,24,168,720)
                    or scope not in scopes or any(type(row[k]) is not int or row[k]<0 for k in ('n','missed'))):
                return False
            seen.add(key)
            if row['nextDue'] is not None:
                due = utc_seconds(row['nextDue'])
                if not since <= due-hours*3600 <= at or due < at-600:
                    return False
            n = row['n']
            if n + row['missed'] > 90:
                return False
            if n < 10 or n < 4*row['missed']:
                if set(row) != base or row['grade'] != ('building' if n < 10 else 'limited'):
                    return False
                continue
            base.update(('median','btc','control','worst','wins','edge'))
            if (not all(in_range(row[k], -100, 100000) for k in ('median','btc','control'))
                    or not in_range(row['worst'], -100, 0) or not in_range(row['edge'], -100100, 100100)
                    or type(row['wins']) is not int or not 0 <= row['wins'] <= n):
                return False
            directional = kind in ('leading','recovering','fading','lagging')
            if directional:
                base.update(('falseSignals','recentFalse'))
                if (type(row['falseSignals']) is not int or type(row['recentFalse']) is not int
                        or not 0 <= row['recentFalse'] <= min(10,row['falseSignals'])
                        or not row['falseSignals'] <= n):
                    return False
            if set(row) != base or (row['grade'] != 'descriptive' and not (
                    directional and row['grade'] == 'weakened' and n >= 20
                    and row['falseSignals'] >= 12 and row['recentFalse'] >= 6)):
                return False
    except (TypeError, ValueError, KeyError, AttributeError, OverflowError, OSError):
        return False
    return True


def valid_indicators(data, market):
    """Public v1 contains derived values only. Keep the legacy snapshot readable."""
    if data is None:
        return True
    fields = {'version', 'asOf', 'since', 'observed', 'sample', 'metrics', 'pairIds', 'pairs', 'journal'}
    if (not isinstance(data, dict) or set(data) not in (fields, fields | {'research'}) or type(data['version']) is not int
            or data['version'] != 1 or data['asOf'] != market.get('fetched_at') or market.get('ok') is not True):
        return False
    try:
        dates = [datetime.fromisoformat(data[k].replace('Z', '+00:00')) for k in ('since', 'observed', 'asOf')]
        since, observed, fetched = dates
        if (any(d.tzinfo is None for d in dates) or since > observed or
                not -60 <= (fetched - observed).total_seconds() <= 600):
            return False
        if data['sample'] is not None:
            sample = datetime.fromisoformat(data['sample'].replace('Z', '+00:00'))
            if not since <= sample <= observed or (observed - sample).total_seconds() > 87000:
                return False
    except (TypeError, AttributeError, ValueError):
        return False
    metrics, ids, pairs = data['metrics'], data['pairIds'], data['pairs']
    if (not isinstance(metrics, dict) or len(metrics) > 1000 or not isinstance(ids, list)
            or len(ids) > 250 or any(not isinstance(k, str) or k not in metrics for k in ids)
            or len(set(ids)) != len(ids) or not isinstance(pairs, list)
            or len(pairs) != len(ids) * (len(ids)-1) // 2
            or any(v is not None and not in_range(v, -1, 1) for v in pairs)):
        return False
    limits = {'rank90': (0, 100), 'vol7': (0, 100000), 'vol30': (0, 100000)}
    for n in (30, 90):
        limits.update({f'corr{n}': (-1, 1), f'beta{n}': (-math.inf, math.inf),
                       f'drawdown{n}': (-100, 0), f'resist{n}': (0, 100), f'downDays{n}': (0, n)})
    for key, row in metrics.items():
        if not COIN_ID_RE.fullmatch(key) or not isinstance(row, dict):
            return False
        if any(type(row.get(k)) is not int or not 0 <= row[k] <= 90 for k in ('days', 'activityDays')):
            return False
        if 'expansion' in row and type(row['expansion']) is not bool:
            return False
        for k in set(row) - {'days', 'activityDays', 'expansion'}:
            if k not in limits or (row[k] is not None and not in_range(row[k], *limits[k])):
                return False
    journal = data['journal']
    if not isinstance(journal, list) or len(journal) > 38:
        return False
    kinds = {'volume', 'heavyRise', 'thinRise', 'busyFlat', 'heavyFall', 'leading', 'recovering',
             'fading', 'lagging', 'expansion', 'intense'}
    kinds.update(f'{side}-{tf}' for side in ('high', 'low') for tf in ('1h', '24h', '7d', '30d'))
    if 'research' in data and not valid_research(data['research'], fetched.timestamp(), kinds):
        return False
    seen = set()
    counts = {'pending', 'missed', 'wins', 'losses', 'n'}
    base = counts | {'kind', 'horizon', 'median', 'market', 'worst'}
    for row in journal:
        if not isinstance(row, dict) or set(row) not in (base, base | {'nextDue', 'examples'}):
            return False
        if (not isinstance(row['kind'], str) or row['kind'] not in kinds or type(row['horizon']) is not int
                or row['horizon'] not in (1, 7) or (row['kind'], row['horizon']) in seen):
            return False
        seen.add((row['kind'], row['horizon']))
        if any(type(row[k]) is not int or row[k] < 0 for k in counts) or max(row['wins'], row['losses']) > row['n']:
            return False
        if 'nextDue' in row and not valid_pending(row, since, observed):
            return False
        for k in ('median', 'market', 'worst'):
            valid = in_range(row[k], -100, 100000) if row['n'] else row[k] is None
            if not valid:
                return False
    return True


def valid_spreads(data):
    # Installed alongside the collector, or run from the checkout's scripts directory.
    here = Path(__file__).resolve().parent
    if here.name == 'scripts' and str(here.parent) not in sys.path:
        sys.path.insert(0, str(here.parent))
    import orbit_spreads
    try:
        return orbit_spreads.valid(data.get('spreads'), utc_seconds(data['snapshot']))
    except (AttributeError, KeyError, ValueError, TypeError, OverflowError):
        return False


def main(path):
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    if not isinstance(d, dict):
        return fail("root is not an object")
    if not isinstance(d.get("snapshot"), str):
        return fail("missing snapshot timestamp")
    try:
        datetime.strptime(d["snapshot"], "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return fail("snapshot timestamp must be UTC ISO-8601")
    coins = d.get("coins")
    if not isinstance(coins, list) or not coins or len(coins) > 1000:
        return fail("coins must be a non-empty list")
    if d.get("count") != len(coins):
        return fail("count does not match coins length")
    if any("xstock" in key.lower() for key in d.get("status", {})):
        return fail("retired source in status")
    if not valid_indicators(d.get('indicators'), d.get('status', {}).get('coingecko_markets', {})):
        return fail('invalid indicators')
    if not valid_context(d):
        return fail('invalid Bitcoin index or community votes')
    if 'spreads' in d and not valid_spreads(d):
        return fail('invalid venue comparisons')
    err = validate_global(d.get("global"))
    if err:
        return fail(err)
    err = validate_macro(d.get("macro"))
    if err:
        return fail(err)
    seen = set()
    for i, c in enumerate(coins):
        if not isinstance(c, dict):
            return fail(f"coin #{i} is not an object")
        cid, sym, name = c.get("id"), c.get("symbol"), c.get("name")
        if not isinstance(cid, str) or not COIN_ID_RE.fullmatch(cid):
            return fail(f"coin #{i} has invalid id")
        if cid in seen:
            return fail(f"duplicate coin id {cid}")
        seen.add(cid)
        if not isinstance(sym, str) or not SYMBOL_RE.fullmatch(sym):
            return fail(f"{cid} has invalid symbol")
        if not clean_text(name, 96):
            return fail(f"{cid} has invalid name")
        if not is_crypto(c):
            return fail(f"{cid} is not a supported crypto asset")
        if c.get("last_updated") is not None:
            observed = c["last_updated"]
            if not clean_text(observed, 40):
                return fail(f"{cid} has invalid last_updated")
            try:
                stamp = datetime.fromisoformat(observed.replace("Z", "+00:00"))
                if stamp.tzinfo is None:
                    return fail(f"{cid} last_updated needs a timezone")
            except ValueError:
                return fail(f"{cid} has invalid last_updated")
        for k in REQUIRED_NUMS:
            if not is_num(c.get(k)) or c[k] < 0:
                return fail(f"{cid} has invalid {k}")
        for k in OPTIONAL_NUMS:
            if c.get(k) is not None and not is_num(c.get(k)):
                return fail(f"{cid} has invalid {k}")
        for k in PCT_NUMS:
            if c.get(k) is not None and not in_range(c.get(k), -100, 100000):
                return fail(f"{cid} has invalid {k}")
        if 'low_24h' in c or 'high_24h' in c:
            if c.get('low_24h') is None or c.get('high_24h') is None or not 0 < c['low_24h'] <= c['current_price'] <= c['high_24h']:
                return fail(f"{cid} has invalid 24h range")
        rank = c.get("market_cap_rank")
        if rank is not None and (not isinstance(rank, int) or rank < 1):
            return fail(f"{cid} has invalid market_cap_rank")
        if c.get("has_logo") is not None and not isinstance(c.get("has_logo"), bool):
            return fail(f"{cid} has invalid has_logo")
        spark = c.get("spark")
        if spark is not None:
            if not isinstance(spark, list) or not 2 <= len(spark) <= 240 or any((not is_num(x) or x < 0) for x in spark):
                return fail(f"{cid} has invalid spark")
    print(f"snapshot ok: {len(coins)} coins")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: validate_snapshot.py PATH", file=sys.stderr)
        sys.exit(2)
    sys.exit(main(sys.argv[1]))
