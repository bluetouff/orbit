"""Private rolling statistics for the shared, dated crypto feed. No user data or I/O to providers."""
import datetime as dt
import json
import math
import os
from pathlib import Path
import sqlite3
import stat
from statistics import median, stdev

from orbit_health import timestamp
import orbit_research as research

DAY = 86400
GRACE = 600
MIN_PEERS = 20
BTC = 'bitcoin'
PERIODS = ('1h', '24h', '7d', '30d')
FIELDS = {p: f'price_change_percentage_{p}_in_currency' for p in PERIODS}


def iso(seconds):
    return dt.datetime.fromtimestamp(seconds, dt.timezone.utc).isoformat()


def turnover(coin):
    if coin['market_cap'] > 0:
        ratio = coin['total_volume'] / coin['market_cap']
        if math.isfinite(ratio * 1000):
            return ratio
    return None


def scores(values):
    if len(values) < MIN_PEERS:
        return {}
    mean = sum(values.values()) / len(values)
    sd = math.sqrt(sum((x - mean) ** 2 for x in values.values()) / len(values))
    if not sd:
        return {}
    return {key: (value - mean) / sd for key, value in values.items()}


def pattern(move, price_z, activity_z):
    """Same directional gates as OrbitCore.activityPattern; parity tested across runtimes."""
    if move > .5 and price_z >= 1.5:
        if activity_z >= 1:
            return 'heavyRise'
        if activity_z <= -.5:
            return 'thinRise'
    if move < -.5 and price_z <= -1.5 and activity_z >= 1:
        return 'heavyFall'
    if abs(move) <= .5 and activity_z > 2:
        return 'busyFlat'
    return None


def rotation(coin, btc):
    factors = []
    for period in ('24h', '7d'):
        a, b = coin.get(FIELDS[period]), btc.get(FIELDS[period])
        if a is None or b is None or min(a, b) <= -100:
            return None
        factors.append((100 + a) / (100 + b))
    last, week = factors
    first = week / last
    if min(abs(first - 1), abs(last - 1)) <= .005 + 1e-12:
        return 'neutral'
    if last > 1:
        return 'leading' if first > 1 else 'recovering'
    return 'fading' if first > 1 else 'lagging'


def readings(rows):
    """Return observable signal families, including empty states for rearming."""
    result = {key: {} for key in rows}
    for period, field in FIELDS.items():
        moves = {k: c[field] for k, c in rows.items() if c.get(field) is not None}
        prices = scores(moves)
        for key, z in prices.items():
            result[key][period] = ('high-' if z > 0 else 'low-') + period if abs(z) > 2 else None
        if period == '24h' and prices:
            activity = scores({k: math.log10(1 + 1000 * r) for k in moves
                               if (r := turnover(rows[k])) is not None})
            for key, z in activity.items():
                result[key]['volume'] = 'volume' if z > 2 else None
                result[key]['pattern'] = pattern(moves[key], prices[key], z)
    for key, coin in rows.items():
        phase = rotation(coin, rows[BTC])
        if key != BTC and phase:
            result[key]['rotation'] = None if phase == 'neutral' else phase
    return result


def correlation(left, right):
    """Pearson correlation and slope of left on right, with an intercept."""
    x_mean, y_mean = sum(left) / len(left), sum(right) / len(right)
    x = [v - x_mean for v in left]
    y = [v - y_mean for v in right]
    xx, yy = sum(v*v for v in x), sum(v*v for v in y)
    xy = sum(a*b for a, b in zip(x, y))
    if not yy or min(right) == max(right):
        return None, None
    slope = xy / yy
    if not xx or min(left) == max(left):
        return None, 0
    return max(-1, min(1, xy / math.sqrt(xx * yy))), slope


def risk(moves, bitcoin):
    result = {'days': len(moves)}
    for n in (7, 30):
        if len(moves) >= n:
            result[f'vol{n}'] = stdev(moves[-n:])
    if len(moves) >= 31:
        baseline = stdev(moves[-31:-1])
        result['expansion'] = bool(baseline and stdev(moves[-8:-1]) < .6 * baseline
                                   and result['vol7'] >= baseline)
    for n in (30, 90):
        if len(moves) < n:
            continue
        sample = moves[-n:]
        wealth = peak = 1
        loss = 0
        for change in sample:
            wealth *= 1 + change / 100
            peak = max(peak, wealth)
            loss = min(loss, 100 * (wealth / peak - 1))
        result[f'drawdown{n}'] = loss
        if len(bitcoin) < n:
            continue
        bench = bitcoin[-n:]
        rho, slope = correlation(sample, bench)
        result[f'corr{n}'], result[f'beta{n}'] = rho, slope
        declines = [a > b for a, b in zip(sample, bench) if b < 0]
        result[f'downDays{n}'] = len(declines)
        if len(declines) >= 5:
            result[f'resist{n}'] = 100 * sum(declines) / len(declines)
    return result


def private_store(directory):
    folder = Path(directory) / '.orbit-indicators'
    folder.mkdir(mode=0o700, exist_ok=True)
    info = folder.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
        raise ValueError('Unsafe statistics directory')
    file = folder / 'v1.sqlite3'
    fd = os.open(file, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid != os.geteuid() or info.st_mode & 0o077):
            raise ValueError('Unsafe statistics store')
    finally:
        os.close(fd)
    db = sqlite3.connect(file, timeout=1, isolation_level=None)
    db.executescript("""
        PRAGMA trusted_schema = OFF;
        PRAGMA secure_delete = ON;
        CREATE TABLE IF NOT EXISTS meta (name TEXT PRIMARY KEY, body TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS daily (day INTEGER PRIMARY KEY, stamp REAL, body TEXT);
        CREATE TABLE IF NOT EXISTS entries (stamp REAL PRIMARY KEY, body TEXT);
        CREATE TABLE IF NOT EXISTS events (
            stamp REAL, asset TEXT, kind TEXT, horizon INTEGER, due REAL,
            closed REAL, change REAL, beat INTEGER, market REAL,
            PRIMARY KEY (stamp, asset, kind, horizon));
        CREATE INDEX IF NOT EXISTS pending ON events(due) WHERE closed IS NULL;
    """)
    return db


def get(db, name, default):
    row = db.execute('SELECT body FROM meta WHERE name=?', (name,)).fetchone()
    return json.loads(row[0]) if row else default


def put(db, name, value):
    db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)', (name, json.dumps(value, allow_nan=False)))


def change(start, end):
    value = 100 * (end / start - 1)
    return value if math.isfinite(value) and -100 < value <= 100000 else None


def daily_stats(db, stamp, since, aligned):
    # One common UTC window per day, anchored to the first dated BTC quote.
    # Missing windows break the series. Only the latest daily price is needed.
    day, offset = divmod(stamp - since, DAY)
    last_day, last_stamp, previous = get(db, 'last', [-1, None, {}])
    if day > last_day and offset <= GRACE:
        prices = {k: c['current_price'] for k, c in aligned.items()}
        values = {k: [change(previous[k], p) if day == last_day + 1 and k in previous else None,
                      turnover(aligned[k])] for k, p in prices.items()}
        db.execute('INSERT INTO daily VALUES (?,?,?)', (day, stamp, json.dumps(values, allow_nan=False)))
        db.execute('DELETE FROM daily WHERE day < ?', (day - 90,))
        put(db, 'last', [day, stamp, prices])
        series, ratios = {}, {}
        for d, body in db.execute('SELECT day,body FROM daily ORDER BY day DESC'):
            for key, (move, ratio) in json.loads(body).items():
                history = series.setdefault(key, [])
                if move is not None and len(history) == day - d and len(history) < 90:
                    history.append(move)
                past = ratios.setdefault(key, [])
                if d < day and ratio is not None and len(past) == day - d - 1:
                    past.append(ratio)
        for history in series.values():
            history.reverse()
        metrics = {k: risk(series[k], series[BTC]) for k in prices}
        for key in prices:
            sample = ratios[key]
            metrics[key]['activityDays'] = len(sample)
        # A triangular matrix of coefficients lets the browser select pairs locally.
        ids = [k for k in prices if len(series[k]) >= 30][:250]
        pairs = []
        for i, key in enumerate(ids):
            for other in ids[:i]:
                rho, _ = correlation(series[key][-30:], series[other][-30:])
                pairs.append(round(rho, 4) if rho is not None else None)
        put(db, 'summary', {'sample': iso(stamp), 'metrics': metrics, 'pairIds': ids, 'pairs': pairs})
        put(db, 'ratios', {k: v for k, v in ratios.items() if len(v) == 90 and k in prices})
    elif last_stamp is None or stamp - last_stamp > DAY + GRACE:
        return {'sample': None, 'metrics': {}, 'pairIds': [], 'pairs': []}
    summary = get(db, 'summary', {})
    for key, history in get(db, 'ratios', {}).items():
        value = turnover(aligned[key]) if key in aligned else None
        if value is not None:
            rank = sum(1 if r < value else .5 if r == value else 0 for r in history)
            summary['metrics'][key]['rank90'] = 100 * rank / len(history)
    return summary


def record_events(db, stamp, rows, prices, metrics):
    states = readings(rows)
    active = get(db, 'active', {})
    new = []
    for key in prices:
        if key == BTC:
            continue
        metric = metrics.get(key, {})
        if 'expansion' in metric:
            states[key]['volatility'] = 'expansion' if metric['expansion'] else None
        if 'rank90' in metric:
            states[key]['intensity'] = 'intense' if metric['rank90'] >= 95 else None
        last = active.setdefault(key, {})
        for family, kind in states[key].items():
            if kind and last.get(family) != kind:
                new.append((key, kind))
            last[family] = kind
        last['seen'] = stamp
    put(db, 'active', {k: v for k, v in active.items() if stamp - v['seen'] < 30 * DAY})
    if new:
        db.execute('INSERT INTO entries VALUES (?,?)', (stamp, json.dumps(prices, allow_nan=False)))
        db.executemany('INSERT INTO events(stamp,asset,kind,horizon,due) VALUES (?,?,?,?,?)',
                       [(stamp, k, kind, n, stamp + n * DAY) for k, kind in new for n in (1, 7)])
    return states, new


def settle(db, stamp, prices):
    # Freeze membership at entry. Mark missed windows explicitly, without using a late price.
    db.execute('UPDATE events SET closed=? WHERE closed IS NULL AND due < ?', (stamp, stamp - GRACE))
    due = db.execute('SELECT DISTINCT stamp,horizon FROM events WHERE closed IS NULL AND due<=?',
                     (stamp,)).fetchall()
    for start, n in due:
        initial = json.loads(db.execute('SELECT body FROM entries WHERE stamp=?', (start,)).fetchone()[0])
        returns = {key: change(value, prices[key]) for key, value in initial.items() if key in prices}
        btc = returns.pop(BTC, None)
        returns = {k: v for k, v in returns.items() if v is not None}
        affected = db.execute('SELECT DISTINCT asset FROM events WHERE stamp=? AND horizon=?',
                              (start, n)).fetchall()
        for (key,) in affected:
            others = [v for k, v in returns.items() if k != key]
            move = returns.get(key)
            if move is None or btc is None or len(others) < MIN_PEERS - 2:
                move = beat = market = None
            else:
                beat, market = int(move > btc), median(others)
            db.execute('''UPDATE events SET closed=?,change=?,beat=?,market=?
                          WHERE stamp=? AND asset=? AND horizon=?''', (stamp, move, beat, market, start, key, n))
    db.execute('DELETE FROM entries WHERE stamp<=?', (stamp - 7 * DAY,))
    db.execute('DELETE FROM events WHERE stamp<?', (stamp - 30 * DAY,))


def journal(db, stamp, prices):
    groups = {}
    cached_start = None
    for kind, horizon, closed, move, beat, market, start, asset, due in db.execute(
            '''SELECT kind,horizon,closed,change,beat,market,stamp,asset,due
               FROM events ORDER BY stamp DESC'''):
        values = groups.setdefault((kind, horizon), {'pending': 0, 'missed': 0, 'wins': 0,
                                                      'losses': 0, 'moves': [], 'peers': [],
                                                      'nextDue': None, 'examples': []})
        if closed is None:
            values['pending'] += 1
            # Newest first, so the final pending row gives the earliest deadline.
            values['nextDue'] = due
            examples = values['examples']
            if asset not in prices or len(examples) >= 3 or any(e['id'] == asset for e in examples):
                continue
            # Quotes can differ from BTC by 60 s at both ends. Wait for a
            # strictly later observation before publishing an interim return.
            interim = None
            if stamp - start > 120:
                if cached_start != start:
                    initial = json.loads(db.execute('SELECT body FROM entries WHERE stamp=?', (start,)).fetchone()[0])
                    cached_start = start
                interim = change(initial[asset], prices[asset])
            examples.append({'id': asset, 'since': iso(start), 'change': interim})
        elif move is None:
            values['missed'] += 1
        else:
            values['moves'].append(move)
            values['peers'].append(market)
            values['wins'] += beat
            values['losses'] += int(move < 0)
    result = []
    for (kind, horizon), group in sorted(groups.items()):
        moves, peers = group.pop('moves'), group.pop('peers')
        if group['nextDue'] is not None:
            group['nextDue'] = iso(group['nextDue'])
        result.append(dict(group, kind=kind, horizon=horizon, n=len(moves),
                           median=median(moves) if moves else None,
                           market=median(peers) if peers else None,
                           worst=min(moves) if moves else None))
    return result


def record_gap(directory, status):
    """Keep only an error category and optional HTTP status, never provider text."""
    at = timestamp(status.get('attempted_at'))
    if at is None:
        return
    db = private_store(directory)
    try:
        db.execute('BEGIN IMMEDIATE')
        research.init(db, at)
        if get(db, 'gap', 0) < at:
            research.append(db, at, dict(type='gap', http=status.get('http_status'),
                                         error=status.get('error')))
            put(db, 'gap', at)
        db.execute('COMMIT')
    finally:
        db.close()


def update(directory, coins, fetched, demo, previous=None):
    """Process each observation once, atomically. Reused snapshots never call this."""
    at = timestamp(fetched)
    rows = {}
    for coin in coins:
        observed = timestamp(coin.get('last_updated'))
        if observed is not None and -60 <= at - observed <= (600 if demo else 180):
            rows[coin['id']] = coin
    if len(rows) < MIN_PEERS or BTC not in rows or rows[BTC]['current_price'] <= 0:
        return None
    stamp = timestamp(rows[BTC]['last_updated'])
    aligned = {k: c for k, c in rows.items() if c['current_price'] > 0
               and abs(timestamp(c['last_updated']) - stamp) <= 60}
    if len(aligned) < MIN_PEERS:
        return None
    db = private_store(directory)
    try:
        db.execute('BEGIN IMMEDIATE')
        last = get(db, 'stamp', None)
        if last is not None and last > stamp:
            return None
        since = get(db, 'since', stamp)
        research.init(db, at)
        summary = daily_stats(db, stamp, since, aligned)
        prices = {k: c['current_price'] for k, c in aligned.items()}
        if last != stamp:
            settle(db, stamp, prices)
            states, new = record_events(db, stamp, rows, prices, summary['metrics'])
            put(db, 'since', since)
            put(db, 'stamp', stamp)
        else:
            states, new = readings(rows), []
        report = research.update(db, at, stamp, coins, aligned, states, new, previous or {})
        if report:
            summary['research'] = report
        summary.update(version=1, asOf=fetched, since=iso(since), observed=iso(stamp), journal=journal(db, stamp, prices))
        json.dumps(summary, allow_nan=False)
        db.execute('COMMIT')
        return summary
    finally:
        db.close()
