#!/usr/bin/env python3
import json
import math
import re
import sys
from datetime import datetime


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

COIN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,79}$", re.I)
SYMBOL_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,19}$", re.I)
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

    def valid_frame(frame):
        if (set(frame) != {'at','seq','hash','active','market','sectors','wave'}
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
        if not at//3600-24 <= hour < last or not valid_frame(frame):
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


def valid_research(data, fetched, kinds):
    try:
        if (not isinstance(data, dict) or set(data) - {'radar'} != {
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
