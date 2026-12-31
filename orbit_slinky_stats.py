"""Private, forward-only assessment of the seven spread series."""
import datetime as dt
import json
import math
import os
import sqlite3
import statistics

import orbit_fragmentation as fragmentation
import orbit_tao as tao
from orbit_spreads import ASSETS, DAY, MAX_AGE

WEEK = 7*DAY
STEP = 300
GAP_THRESHOLD = 10
SERIES = (*ASSETS, 'dex:ethereum', 'dex:chainlink')
CHANGE = 'price_change_percentage_24h_in_currency'


def timestamp(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError
    stamp = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    if not stamp.tzinfo:
        raise ValueError
    return int(stamp.timestamp())


def number(x):
    return type(x) in (float, int) and -1e15 < x < 1e15


def context(data, now):
    status = data['status']['coingecko_markets']
    if status['ok'] is not True or not now-420 <= timestamp(status['fetched_at']) <= now:
        return {}
    if not isinstance(data['coins'], list) or len(data['coins']) > 2000:
        return {}
    seen, prices, activity, changes = set(), {}, {}, {}
    for c in data['coins']:
        cid = c['id']
        if not isinstance(cid, str) or cid in seen:
            return {}
        seen.add(cid)
        try:
            stamp = timestamp(c.get('last_updated'))
        except (ValueError, OverflowError):
            continue
        price = c.get('current_price')
        if (not now-600 <= stamp <= now or c.get('asset_type', 'crypto') != 'crypto'
                or not number(price) or price < 1e-15):
            continue
        prices[cid] = (stamp, price)
        cap, volume, change = c.get('market_cap'), c.get('total_volume'), c.get(CHANGE)
        if number(change) and -100 < change < 1e6:
            changes[cid] = change
            if number(cap) and cap >= 1 and number(volume) and volume >= 0:
                activity[cid] = math.log10(1+1000*volume/cap)
    sd = statistics.pstdev(activity.values()) if len(activity) >= 20 else 0
    mean = statistics.mean(activity.values()) if sd else None
    if 'bitcoin' not in prices:
        return {}
    btc_at, btc = prices['bitcoin']
    quotes = {}
    for cid in ASSETS.keys() & prices.keys():
        at, price = prices[cid]
        if abs(at-btc_at) > 60:
            continue
        z = (activity[cid]-mean)/sd if sd and cid in activity else None
        relative = None
        if cid != 'bitcoin' and cid in changes and 'bitcoin' in changes:
            relative = 100*((100+changes[cid])/(100+changes['bitcoin'])-1)
        quotes[cid] = (at, price, btc_at, btc, z, relative)
    return quotes


def open_study(path, now):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    # An existing, unrecognised database must never create a fresh window.
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
        db.executescript("""
            BEGIN IMMEDIATE;
            CREATE TABLE study(start INTEGER NOT NULL);
            CREATE TABLE cooldown(source TEXT PRIMARY KEY, until_at INTEGER, code INTEGER);
            CREATE TABLE ticks(slot INTEGER PRIMARY KEY, at INTEGER);
            CREATE TABLE quotes(slot INTEGER, cid TEXT, observed INTEGER, price REAL,
                btc_at INTEGER, btc REAL, z REAL, relative REAL, PRIMARY KEY(slot,cid));
            CREATE INDEX future ON quotes(cid,observed,slot);
            CREATE TABLE gaps(series TEXT,slot INTEGER,at INTEGER,first INTEGER,last INTEGER,
                low TEXT,high TEXT,bps REAL,baseline INTEGER,percentile REAL,streak INTEGER,
                unusual INTEGER,episode INTEGER,qualified INTEGER,PRIMARY KEY(series,slot));
            CREATE INDEX history ON gaps(series,at);
            CREATE INDEX events ON gaps(series) WHERE episode=1;
        """)
        db.execute('INSERT INTO study VALUES (?)', (now,))
        db.commit()
    (row,) = db.execute('SELECT start FROM study').fetchall()
    if type(row[0]) is not int or not 0 < row[0] <= now:
        raise ValueError('Invalid study start')
    return db, row[0]


def reserve(db, slot):
    if not 0 <= slot < WEEK//STEP:
        return False
    with db:
        return db.execute('INSERT OR IGNORE INTO ticks(slot) VALUES (?)', (slot,)).rowcount == 1


def record(db, slot, samples, quotes, now, *, raw=False):
    with db:
        if not db.execute('UPDATE ticks SET at=? WHERE slot=? AND at IS NULL', (now, slot)).rowcount:
            raise ValueError('Invalid or duplicate observation')
        for cid, quote in quotes.items():
            db.execute('INSERT INTO quotes VALUES (?,?,?,?,?,?,?,?)', (slot, cid, *quote))
        for series, s in samples.items():
            if series not in SERIES or s['quote'] != ('USDC' if ':' in series else 'USD'):
                raise ValueError('Incompatible comparison')
            if not now-300 <= s['from'] <= s['to'] <= s['at'] <= now:
                continue
            cid = series.split(':')[-1]
            period = 2 if ':' in series else 1
            prev = db.execute('SELECT * FROM gaps WHERE series=? ORDER BY slot DESC LIMIT 1',
                              (series,)).fetchone()
            if prev and (s['from'] <= prev['last'] or slot <= prev['slot']):
                continue
            bps = s['bps']
            if raw:
                # The v1 table is append-only. Preserve original gaps, never score receipt times.
                db.execute('INSERT INTO gaps VALUES (?,?,?,?,?,?,?,?,0,NULL,0,0,0,0)',
                           (series, slot, now, s['from'], s['to'], s['low'], s['high'], bps))
                continue
            count, smaller = db.execute('SELECT count(*),sum(bps<?) FROM gaps WHERE series=? AND at>?',
                                        (bps, series, now-DAY)).fetchone()
            # Strict rank against exclusively earlier samples. A tie cannot beat itself.
            rank = 100*smaller/count if count >= 12 else None
            continues = (prev and prev['slot'] == slot-period and prev['low'] == s['low']
                         and now-prev['at'] <= period*STEP+90)
            streak = (prev['streak']+1 if continues else 1) if bps >= GAP_THRESHOLD else 0
            unusual = streak >= 2 and rank is not None and rank >= 95
            episode = unusual and not (continues and prev['unusual'])
            z, relative = quotes[cid][-2:] if cid in quotes else (None, None)
            qualified = unusual and z is not None and z >= 1 and relative is not None and abs(relative) >= .5
            db.execute('INSERT INTO gaps VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       (series, slot, now, s['from'], s['to'], s['low'], s['high'], bps,
                        count, rank, streak, unusual, episode, qualified))


def median(values):
    return round(statistics.median(values), 5) if values else None


def outcomes(db, series, hours, now, end):
    """Freeze qualification at onset. Measure future spread and price independently."""
    groups = {name: dict(episodes=0, pending=0, censored=0, usd=[], vs_btc=[], change_bps=[])
              for name in ('all', 'qualified')}
    cid = series.split(':')[-1]
    events = db.execute('''SELECT g.*,q.price,q.btc FROM gaps g LEFT JOIN quotes q
                           ON q.slot=g.slot AND q.cid=? WHERE g.series=? AND g.episode=1''', (cid, series))
    for event in events:
        due = event['at']+hours*3600
        cutoff = min(due+600, end-1, now)
        gap = db.execute('''SELECT bps FROM gaps WHERE series=? AND at BETWEEN ? AND ?
                            AND first>=? ORDER BY at LIMIT 1''', (series, due, cutoff, due)).fetchone()
        quote = db.execute('''SELECT q.price,q.btc FROM quotes q JOIN ticks t USING(slot)
                              WHERE q.cid=? AND q.observed BETWEEN ? AND ? AND q.btc_at>=?
                              AND t.at<=? ORDER BY q.observed,q.slot LIMIT 1''',
                           (cid, due, cutoff, due, cutoff)).fetchone()
        for name, result in groups.items():
            if name == 'qualified' and not event['qualified']:
                continue
            result['episodes'] += 1
            if due >= end:
                result['censored'] += 1
            elif now < min(due+600, end) and (not gap or not quote):
                result['pending'] += 1
            else:
                if gap:
                    result['change_bps'].append(gap['bps']-event['bps'])
                if quote and event['price']:
                    factor = quote['price']/event['price']
                    result['usd'].append(100*(factor-1))
                    if cid != 'bitcoin':
                        result['vs_btc'].append(100*(factor/(quote['btc']/event['btc'])-1))
    for result in groups.values():
        for key in ('usd', 'vs_btc', 'change_bps'):
            values = result[key]
            result[key] = {'n': len(values), 'median': median(values)}
        due = result['episodes']-result['pending']-result['censored']
        result['missing_price'] = due-result['usd']['n']
        result['missing_gap'] = due-result['change_bps']['n']
    return groups


def open_review(path, start):
    review, anchor = open_study(path, start)
    if anchor != start:
        review.close()
        raise ValueError('Different study window')
    review.executescript("""
        CREATE TABLE IF NOT EXISTS checks(slot INTEGER, cid TEXT, verdict TEXT, detail TEXT, has_sample INTEGER,
            PRIMARY KEY(slot,cid));
        CREATE INDEX IF NOT EXISTS by_asset ON checks(cid,slot);
        CREATE TABLE IF NOT EXISTS incidents(cid TEXT, venue TEXT, kind TEXT, ref TEXT,
            announced INTEGER, first_slot INTEGER, last_slot INTEGER, cleared INTEGER,
            PRIMARY KEY(cid,venue,kind,ref,first_slot));
        CREATE TABLE IF NOT EXISTS transitions(cid TEXT, venue TEXT, slot INTEGER, at INTEGER,
            last_seen INTEGER, market TEXT, mode TEXT, limits TEXT, PRIMARY KEY(cid,venue,slot));
        CREATE TABLE IF NOT EXISTS reopenings(cid TEXT, venue TEXT, slot INTEGER, detected INTEGER,
            announced INTEGER, trade INTEGER, normalized INTEGER, interrupted INTEGER, PRIMARY KEY(cid,venue,slot));
        CREATE TABLE IF NOT EXISTS price_only(cid TEXT, slot INTEGER, first INTEGER, last INTEGER,
            bps REAL, PRIMARY KEY(cid,slot));
        CREATE TABLE IF NOT EXISTS fragments(cid TEXT, slot INTEGER, first INTEGER, last INTEGER,
            bps REAL, PRIMARY KEY(cid,slot));
        CREATE INDEX IF NOT EXISTS ongoing ON incidents(cid,venue) WHERE cleared IS NULL;
    """)
    tao.initialize(review)
    return review


def track(db, cid, venue, info, slot, now):
    """Only close a previously observed condition after a successful check of that condition."""
    issues = {(k, ''): None for k in info['flags'] if k in
              ('stale', 'deposit', 'withdrawal', 'restricted', 'halted')}
    for notice in info['notices']:
        for k in notice['flags']:
            issues.pop((k, ''), None)
            issues[k, notice['ref']] = notice['start']
    for kind, ref in db.execute('SELECT kind,ref FROM incidents WHERE cid=? AND venue=? AND cleared IS NULL',
                                 (cid, venue)).fetchall():
        if (kind, ref) in issues:
            continue
        if 'unknown' in info['flags'] or (kind == 'stale' and info['last'] is None):
            continue
        db.execute('''UPDATE incidents SET cleared=? WHERE cid=? AND venue=? AND kind=? AND ref=?
                      AND cleared IS NULL''', (now, cid, venue, kind, ref))
    for (kind, ref), announced in issues.items():
        updated = db.execute('''UPDATE incidents SET last_slot=? WHERE cid=? AND venue=? AND kind=? AND ref=?
                                AND cleared IS NULL''', (slot, cid, venue, kind, ref))
        if not updated.rowcount:
            db.execute('INSERT INTO incidents VALUES (?,?,?,?,?,?,?,NULL)',
                       (cid, venue, kind, ref, announced, slot, slot))


def market_history(db, cid, venue, info, slot, now):
    """Retain the reported trading state separately from trade freshness and transfer flags."""
    market = info['market']
    limits = ','.join(sorted(set(info['flags']) & {'deposit', 'withdrawal', 'transfers'}))
    previous = db.execute('''SELECT market,mode,limits,slot FROM transitions
                             WHERE cid=? AND venue=? ORDER BY slot DESC LIMIT 1''', (cid, venue)).fetchone()
    if not previous or tuple(previous)[:3] != (market, info['mode'], limits):
        db.execute('INSERT INTO transitions VALUES (?,?,?,?,?,?,?,?)',
                   (cid, venue, slot, now, now, market, info['mode'], limits))
    else:
        db.execute('UPDATE transitions SET last_seen=? WHERE cid=? AND venue=? AND slot=?',
                   (now, cid, venue, previous['slot']))
    if market == 'halted':
        if not previous or previous['market'] != 'halted':
            db.execute('''UPDATE reopenings SET interrupted=? WHERE cid=? AND normalized IS NULL
                          AND detected<? AND interrupted IS NULL''', (now, cid, now))
        return
    trade = info['last']
    if (market == 'unknown' or info['mode'] in ('cancel_only', 'auction_mode', 'post_only')
            or trade is None or not now-MAX_AGE <= trade <= now):
        return
    # A previous v2 headline alone is not evidence that matching actually stopped.
    halt = db.execute("""SELECT last_seen FROM transitions WHERE cid=? AND venue=?
                         AND market='halted' ORDER BY slot DESC LIMIT 1""", (cid, venue)).fetchone()
    announced = max((i['resumed'] for i in info['notices'] if i['resumed']), default=None)
    since = max(announced or 0, halt[0] if halt else 0)
    if not since or trade <= since:
        return
    previous = db.execute('SELECT max(detected) FROM reopenings WHERE cid=? AND venue=?', (cid, venue)).fetchone()[0]
    if previous is None or since > previous:
        db.execute('''INSERT INTO reopenings(cid,venue,slot,detected,announced,trade)
                      VALUES (?,?,?,?,?,?)''', (cid, venue, slot, now, announced, trade))


def settle(db, cid, match, slot, now):
    """Two separate post-reopening sub-threshold observations, with no gaps in between."""
    if match['bps'] >= GAP_THRESHOLD:
        return
    prev = db.execute('''SELECT slot,first,at,bps FROM gaps WHERE series=? AND slot=?
                      UNION ALL SELECT slot,first,t.at,bps FROM price_only JOIN ticks t USING(slot)
                      WHERE cid=? AND slot=?''', (cid, slot-1, cid, slot-1)).fetchone()
    if fragmentation.converged(prev, slot, now, match['bps'], GAP_THRESHOLD, STEP):
        db.execute('''UPDATE reopenings SET normalized=? WHERE cid=? AND detected<=?
                      AND normalized IS NULL AND interrupted IS NULL''', (now, cid, prev['first']))


def diagnostics(raw, db, cid, latest, now, end):
    finished = now >= end
    transitions = [dict(r) for r in db.execute('''SELECT venue,at,market,mode,limits FROM transitions
        WHERE cid=? ORDER BY slot DESC,venue LIMIT 24''', (cid,))]
    for row in transitions:
        row['limits'] = row['limits'].split(',') if row['limits'] else []
    recoveries = []
    for r in db.execute('''SELECT venue,detected,trade,announced,normalized,interrupted FROM reopenings
                           WHERE cid=? ORDER BY slot DESC,venue LIMIT 12''', (cid,)):
        state = ('normalized' if r['normalized'] else 'interrupted' if r['interrupted'] else
                 'censored' if finished else 'pending')
        recoveries.append(dict(r, status=state, seconds=r['normalized']-r['detected'] if r['normalized'] else None))
    # Decode only rejected observations. Older v2 evidence may give the flag but no more detail.
    rejected = {}
    for row in db.execute("""SELECT t.at,c.verdict,c.detail FROM checks c JOIN ticks t USING(slot)
                             WHERE c.cid=? AND c.has_sample=1 AND c.verdict!='verified'""", (cid,)):
        causes = set()
        if row['verdict'] != 'blocked':
            causes.add(('pair', row['verdict']))
        for venue, info in json.loads(row['detail']).items():
            for flag in info['flags']:
                evidence = info.get('evidence')
                if flag == 'unmatched' and evidence in ('no_price', 'later_only', 'outside_window', 'empty'):
                    flag = evidence
                if flag == 'unknown' and evidence in ('invalid', 'unavailable', 'empty'):
                    flag = evidence
                if flag == 'restricted' and info.get('mode'):
                    flag = info['mode']
                causes.add((venue, flag))
        for venue, reason in causes or {('pair', row['verdict'])}:
            entry = rejected.setdefault((venue, reason), dict(venue=venue, reason=reason, count=0, at=0))
            entry['count'] += 1
            entry['at'] = max(entry['at'], row['at'])
    reasons = sorted(rejected.values(), key=lambda x: (-x['count'], x['venue'], x['reason']))
    return dict(transitions=transitions, reopenings=recoveries, rejections=reasons,
                fragmentation=fragmentation.report(raw, db, cid, latest, now, end, GAP_THRESHOLD, STEP))


def review_slot(db, slot, checks, samples, quotes, now, observed, fragments, price_only):
    """One transaction for evidence, baselines, streaks and performance. No partial review on timeout."""
    db.execute('BEGIN IMMEDIATE')
    try:
        db.execute('INSERT INTO ticks(slot) VALUES (?)', (slot,))
        for cid, (verdict, sources) in checks.items():
            db.execute('INSERT INTO checks VALUES (?,?,?,?,?)',
                       (slot, cid, verdict, json.dumps(sources, allow_nan=False, separators=(',', ':')),
                        cid in observed))
            for venue, info in sources.items():
                track(db, cid, venue, info, slot, now)
                market_history(db, cid, venue, info, slot, now)
            if verdict == 'fragmented':
                gap = fragments[cid]
                db.execute('INSERT INTO fragments VALUES (?,?,?,?,?)',
                           (cid, slot, gap['from'], gap['to'], gap['bps']))
            if verdict == 'price_only':
                gap = price_only[cid]
                db.execute('INSERT INTO price_only VALUES (?,?,?,?,?)',
                           (cid, slot, gap['from'], gap['to'], gap['bps']))
                settle(db, cid, gap, slot, now)
            if verdict == 'verified':
                settle(db, cid, samples[cid], slot, now)
        record(db, slot, samples, quotes, now)
    except BaseException:
        db.rollback()
        raise


def incident_history(db, cid, now, end):
    rows = db.execute('''SELECT i.*, t.at AS seen, l.at AS last_seen, q.price, q.btc, q.observed
        FROM incidents i JOIN ticks t ON t.slot=i.first_slot JOIN ticks l ON l.slot=i.last_slot
        LEFT JOIN quotes q ON q.cid=i.cid AND q.slot=i.first_slot
        WHERE i.cid=? ORDER BY i.cleared IS NULL DESC, i.first_slot DESC LIMIT 20''', (cid,))
    history = []
    for row in rows:
        item = {k: row[k] for k in ('venue', 'kind', 'ref', 'announced', 'seen', 'last_seen', 'cleared', 'observed')}
        for hours in fragmentation.HOURS:
            due = row['seen']+hours*3600
            cutoff = min(due+600, now, end-1)
            future = db.execute('''SELECT q.* FROM quotes q JOIN ticks t USING(slot) WHERE q.cid=?
                AND q.observed BETWEEN ? AND ? AND q.btc_at>=? AND t.at<=? ORDER BY q.observed,q.slot LIMIT 1''',
                                (cid, due, cutoff, due, cutoff)).fetchone()
            status = ('censored' if due >= end else 'missing' if not row['price'] else 'measured' if future
                      else 'pending' if now < min(due+600, end) else 'missing')
            result = dict(status=status)
            if status == 'measured':
                factor = future['price']/row['price']
                result.update(at=future['observed'], usd=round(100*(factor-1), 5),
                              vs_btc=round(100*(factor*row['btc']/future['btc']-1), 5) if cid != 'bitcoin' else None)
            item[str(hours)] = result
        history.append(item)
    return history


def publish(db, directory, start, now, *, review):
    end = start+WEEK
    slots = db.execute('SELECT count(at) FROM ticks').fetchone()[0]
    latest = db.execute('SELECT max(slot) FROM ticks WHERE at IS NOT NULL').fetchone()[0]
    report = dict(version=6, start=start, end=end, at=min(now, end), finished=now >= end,
                  slots=slots, expected=min(WEEK//STEP, 1+(now-start)//STEP),
                  cooldown=[dict(r) for conn in (db, review) for r in
                            conn.execute('SELECT * FROM cooldown WHERE until_at>?', (now,))], series=[])
    for key in SERIES:
        count = db.execute('SELECT count(*) FROM gaps WHERE series=?', (key,)).fetchone()[0]
        history = []
        for raw in db.execute('''SELECT slot,at,first,last,low,high,bps FROM gaps
                                 WHERE series=? ORDER BY slot DESC LIMIT 24''', (key,)):
            check = review.execute('SELECT verdict FROM checks WHERE slot=? AND cid=?', (raw['slot'], key)).fetchone()
            history.append(dict(raw, verdict=check[0] if check else 'unverified'))
        rows = review.execute('''SELECT g.*,q.observed,q.btc_at,q.z,q.relative FROM gaps g
                             LEFT JOIN quotes q ON q.slot=g.slot AND q.cid=?
                             WHERE g.series=? ORDER BY g.slot DESC LIMIT 24''', (key, key))
        verified = [dict(row) for row in rows]
        n = review.execute('SELECT count(*) FROM gaps WHERE series=?', (key,)).fetchone()[0]
        checked = review.execute('SELECT count(*) FROM checks WHERE cid=? AND has_sample=1', (key,)).fetchone()[0]
        current = review.execute('''SELECT t.at,c.* FROM checks c JOIN ticks t USING(slot)
                                    WHERE c.cid=? AND c.slot=?''', (key, latest)).fetchone()
        quality = dict(verdict='unverified', at=None, venues={})
        if current:
            detail = json.loads(current['detail'])
            # Do not present an old v2 classification as a fresh v3 reading on upgrade.
            if all('market' in info for info in detail.values()):
                quality.update(verdict=current['verdict'], at=current['at'], venues=detail)
        report['series'].append(dict(key=key, count=count, history=history, checked=checked, verified_count=n, verified=verified,
                                     **diagnostics(db, review, key, latest, now, end),
                                     quality=quality, incidents=incident_history(review, key, now, end),
                                     results={str(h): outcomes(review, key, h, now, end) for h in fragmentation.HOURS}))
        if key == tao.CID:
            report['series'][-1]['tao'] = tao.summary(review, latest, now)
    tmp = directory/'report.tmp'
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(report, stream, allow_nan=False, separators=(',', ':'))
    os.replace(tmp, directory/'report.json')
    return report
