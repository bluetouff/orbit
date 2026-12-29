"""Orbit Research v1. Private evidence and prospective, non-overlapping cohorts.

Runs inside the existing indicator transaction. No network, wall-clock lookups,
or watchlists. Only the derived report leaves the private store.
"""
from collections import defaultdict
import datetime as dt
import hashlib
import json
import math
import os
import stat
from statistics import median
import zlib

import orbit_radar
import orbit_observatory
from orbit_health import timestamp

DAY = 86400
GRACE = 600
HOURS = (1, 24, 168, 720)
MIN_WINDOWS = 10
DIRECTION = {'leading': 1, 'recovering': 1, 'fading': -1, 'lagging': -1}
INSTRUMENTS = ('us', 'eu', 'yen', 'energie', 'debt')
TONES = ('calm', 'moderate', 'elevated', 'stress', 'crisis')
ZERO = '0' * 64
BTC = 'bitcoin'
MOVE = 'price_change_percentage_24h_in_currency'


def iso(at):
    return dt.datetime.fromtimestamp(at, dt.timezone.utc).isoformat()


def encode(obj):
    return json.dumps(obj, sort_keys=True, allow_nan=False, separators=(',', ':')).encode()


def risk_frame(feed, at):
    """Allowlist the public risk fields. Never pass through provider paths or URLs."""
    generated = timestamp(feed['generated'])
    if feed['version'] != '2' or generated is None or not 0 <= at - generated <= 1800:
        raise ValueError('Unavailable risk snapshot')
    rows = {}
    for key in INSTRUMENTS:
        item = feed['indices'].get(key) or {}
        value = item.get('value')
        dates = [timestamp(item.get(p)) for p in ('observedAt', 'sourcePublishedAt', 'retrievedAt')]
        if (item.get('key') != key or item.get('sourceStatus') != 'ok'
                or item.get('timelinessStatus') != 'fresh' or item.get('scale') != 100
                or item.get('tone') not in TONES or type(value) not in (int, float)
                or not 0 <= value <= 100 or any(x is None or x > generated for x in dates)
                or dates[1] > dates[2]):
            continue
        rows[key] = dict(value=value, tone=item['tone'], observed=iso(dates[0]),
                         published=iso(dates[1]), retrieved=iso(dates[2]),
                         nominal=item.get('qualityStatus') == 'nominal' and item.get('fallbackUsed') is False)
    if not rows:
        raise ValueError('No valid risk observations')
    return dict(generated=iso(generated), received=iso(at), indices=rows)


def context(previous, at):
    # The fast quote publication always precedes the optional network calls.
    status = previous.get('status') or {}
    source = previous.get('l0g')
    if not (source and status.get('l0g', {}).get('ok')
            and timestamp(source['generated']) <= timestamp(source['received']) <= at
            and at - timestamp(source['generated']) <= 1800):
        source = None
    fear = previous.get('fear_greed')
    if not (fear and status.get('alternative_me', {}).get('ok')
            and at // DAY == timestamp(fear['observed_at']) // DAY
            and timestamp(fear['observed_at']) <= at):
        fear = None
    votes = {key: row for key, row in (previous.get('votes') or {}).items()
             if row.get('ok') and 0 <= at - timestamp(row['fetched_at']) <= 90000}
    return dict(macro=source, fear=fear, votes=votes)


def digest(previous, body):
    return hashlib.sha256(bytes.fromhex(previous) + body).hexdigest()


def accumulate(day, frame):
    day.setdefault('collections', 0)
    day.setdefault('gaps', 0)
    events = day.setdefault('events', {})
    if frame['type'] == 'market':
        day['collections'] += 1
        for _, kind in frame['events']:
            events[kind] = events.get(kind, 0) + 1
    elif frame['type'] == 'gap':
        day['gaps'] += 1
    return day


def append(db, at, frame):
    head = db.execute('SELECT seq,at,hash FROM ledger ORDER BY seq DESC LIMIT 1').fetchone()
    seq, last, prev = head or (0, at, ZERO)
    if at < last:
        raise ValueError('Ledger clock regressed')
    body = encode(dict(frame, seq=seq+1, at=at, version=1))
    value = digest(prev, body)
    db.execute('INSERT INTO ledger VALUES(?,?,?,?,?)', (seq+1, at, prev, value, zlib.compress(body, 3)))
    cached = db.execute("SELECT body FROM meta WHERE name='utc_day'").fetchone()
    day = json.loads(cached[0]) if cached else {}
    if head and last // DAY < at // DAY:
        db.execute('INSERT INTO seals VALUES(?,?,?,?)', (iso(last)[:10], seq, prev, encode(day)))
        day = {}
    db.execute("INSERT OR REPLACE INTO meta VALUES('utc_day',?)", (encode(accumulate(day, frame)),))
    return value


def verify(db, anchor=None):
    """Verify every private frame, including a previously witnessed hash if supplied."""
    previous, seen, n, last = ZERO, anchor is None, 0, None
    seals, day = {}, {}
    observations = 0
    indexed = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='observation_results'").fetchone()
    for seq, at, prev, value, blob in db.execute('SELECT * FROM ledger ORDER BY seq'):
        body = zlib.decompress(blob)
        data = json.loads(body)
        if (prev != previous or seq != n + 1 or data['seq'] != seq or at != data['at']
                or (last is not None and last > at) or value != digest(prev, body)):
            raise ValueError('Broken ledger chain')
        if last is not None and last // DAY < at // DAY:
            seals[iso(last)[:10]] = (n, previous, encode(day))
            day = {}
        for entry in data.get('observatory', {}).get('settled', []):
            row = indexed and db.execute(
                'SELECT * FROM observation_results WHERE study=? AND identifier=? AND context=? AND hours=? AND start=?',
                entry[:5]).fetchone()
            if not row or list(row) != entry:
                raise ValueError('Observation differs from the ledger')
            observations += 1
        accumulate(day, data)
        previous, last, n = value, at, seq
        seen |= value == anchor
    if not n or not seen or seals != {d: (s, h, b) for d, s, h, b in db.execute('SELECT * FROM seals')}:
        raise ValueError('Missing ledger, anchor or day')
    if indexed and db.execute('SELECT count(*) FROM observation_results').fetchone()[0] != observations:
        raise ValueError('Unexpected observation outside the ledger')
    return n, previous


def init(db, at):
    # No executescript here. It would commit the outer transaction before migration.
    db.execute('''CREATE TABLE IF NOT EXISTS ledger (
        seq INTEGER PRIMARY KEY, at REAL NOT NULL, prev TEXT, hash TEXT UNIQUE, body BLOB)''')
    db.execute('CREATE INDEX IF NOT EXISTS by_time ON ledger(at)')
    db.execute('CREATE TABLE IF NOT EXISTS seals(day TEXT PRIMARY KEY, seq INTEGER, hash TEXT, body BLOB)')
    db.execute('''CREATE TABLE IF NOT EXISTS results(
        kind TEXT, hours INTEGER, start REAL, scope TEXT, move REAL, btc REAL, control REAL,
        drawdown REAL, PRIMARY KEY(kind,hours,scope,start))''')
    for table in ('ledger', 'seals', 'results'):
        for op in ('UPDATE', 'DELETE'):
            db.execute(f"""CREATE TRIGGER IF NOT EXISTS guard_{table}_{op}
                BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT,'Immutable history'); END""")
    if not db.execute('SELECT 1 FROM ledger LIMIT 1').fetchone():
        legacy = {key: list(db.execute(f'SELECT * FROM {key} ORDER BY rowid'))
                  for key in ('events', 'entries', 'daily', 'meta')}
        append(db, at, dict(type='migration', legacy=legacy))


def ranks(rows, phases):
    """Competition ranks among aligned members of the same phase. Ties share a rank."""
    groups = defaultdict(list)
    for key, phase in phases.items():
        if phase:
            groups[phase].append((rows[key][MOVE], key))
    out = {}
    for phase, group in groups.items():
        last = None
        for i, (move, key) in enumerate(sorted(group, reverse=True), 1):
            if last != move:
                rank = i
            last = move
            out[key] = dict(phase=phase, rank=rank, total=len(group),
                            relative=100*((100+move)/(100+rows[BTC][MOVE])-1))
    return out


def rebound(state, at, ranks_by_id):
    """First observed positive BTC-relative reversal after broad relative weakness."""
    pool = state.get('decline')
    if pool and (at - pool['start'] > DAY or at - state['last'] > GRACE):
        pool = None
    weak = [k for k, r in ranks_by_id.items() if r['relative'] < -.5 - 1e-10]
    broad = len(ranks_by_id) >= 20 and len(weak) >= len(ranks_by_id)*.6
    if not pool and broad and not state.get('broad'):
        pool = dict(start=at, ids=sorted(weak), first=[], recovered=None)
    if pool and not pool['first']:
        pool['first'] = [k for k in pool['ids'] if k in ranks_by_id and ranks_by_id[k]['relative'] > .5 + 1e-10]
        if pool['first']:
            pool['recovered'] = at
    state.update(decline=pool, broad=broad, last=at)
    if pool:
        return dict(start=iso(pool['start']), total=len(pool['ids']), first=pool['first'],
                    recovered=iso(pool['recovered']) if pool['recovered'] else None)


def band(item):
    if not item or item['total'] < 10:
        return None
    return 'top' if item['rank'] <= item['total'] / 3 else (
        'bottom' if item['rank'] > 2 * item['total'] / 3 else 'middle')


def controls(key, kind, rows, states):
    """Freeze up to five nearest capitalizations outside the active signal."""
    cap = rows[key]['market_cap']
    if cap <= 0:
        return []
    family = next(f for f, signal in states[key].items() if signal == kind)
    choices = [(abs(math.log(c['market_cap']) - math.log(cap)), k)
               for k, c in rows.items() if k not in (BTC, key) and c['market_cap'] > 0
               and family in states[k] and states[k][family] != kind
               and cap / 4 <= c['market_cap'] <= 4 * cap]
    return [k for _, k in sorted(choices)[:5]]


def enter(at, kind, ids, rows, states, ranks_by_id, macro):
    peers = {k: controls(k, kind, rows, states) for k in ids}
    universe = {BTC, *ids, *(x for group in peers.values() for x in group)}
    initial = {k: rows[k]['current_price'] for k in sorted(universe)}
    groups = {'all': ids}
    if kind in DIRECTION:
        for key in ids:
            level = band(ranks_by_id.get(key))
            if level:
                groups.setdefault(level, []).append(key)
    for key, item in (macro or {}).get('indices', {}).items():
        if item['nominal']:
            groups[key + '/' + item['tone']] = ids
    return dict(start=at, initial=initial, peers=peers, groups=groups,
                peaks={k: initial[k] for k in ids}, losses=dict.fromkeys(ids, 0))


def resolve(cohort, current, due, at):
    """One equally weighted window per kind. Missing endpoints never use late quotes."""
    for k in cohort['peers']:
        if k not in current:
            continue
        c = current[k]
        if not cohort['start'] < timestamp(c['last_updated']) <= due + GRACE:
            continue
        p = c['current_price']
        peak = cohort['peaks'][k] = max(p, cohort['peaks'][k])
        cohort['losses'][k] = min(cohort['losses'][k], 100*(p / peak - 1))
    if at < due:
        return None
    moves = {}
    if at <= due + GRACE:
        for k, p in cohort['initial'].items():
            if k in current and due <= timestamp(current[k]['last_updated']) <= at:
                move = 100*(current[k]['current_price']/p-1)
                if -100 < move <= 100000:
                    moves[k] = move
        # Wait for the next aligned observation, never publish before the cutoff.
        previous = cohort.get('candidate', {})
        if BTC in previous and (BTC not in moves or len(previous) > len(moves)):
            moves = previous
            cohort['losses'] = cohort['candidateLosses'].copy()
        if len(moves) < len(cohort['initial']) and at < due + GRACE:
            cohort['candidate'] = moves
            cohort['candidateLosses'] = cohort['losses'].copy()
            return None
    elif 'candidate' in cohort:
        moves = cohort['candidate']
        cohort['losses'] = cohort['candidateLosses']
    pairs = {}
    for k, peers in cohort['peers'].items():
        controls = [moves[x] for x in peers if x in moves]
        if BTC in moves and k in moves and len(controls) >= 3:
            pairs[k] = (moves[k], median(controls), cohort['losses'][k])
    out = {}
    for scope, ids in cohort['groups'].items():
        sample = [pairs[k] for k in ids if k in pairs]
        # At least 80% of the initially selected assets must be measurable.
        if len(sample) * 5 < len(ids) * 4:
            out[scope] = [None] * 4
        else:
            changes, peers, losses = zip(*sample)
            out[scope] = [median(changes), moves[BTC], median(peers), min(losses)]
    return out


def track(db, at, state, rows, states, events, ranked, macro):
    closed, opened = {}, {}
    pending = state.setdefault('pending', {})
    for label, item in list(pending.items()):
        kind, hours = label.split(':')
        result = resolve(item, rows, item['start'] + int(hours)*3600, at)
        if result is None:
            continue
        db.executemany('INSERT INTO results VALUES(?,?,?,?,?,?,?,?)',
                       [(kind, int(hours), item['start'], scope, *values) for scope, values in result.items()])
        closed[label] = dict(start=item['start'], results=result)
        del pending[label]
    by_kind = defaultdict(list)
    for k, kind in events:
        if k in rows:
            by_kind[kind].append(k)
    for kind, ids in by_kind.items():
        for hours in HOURS:
            label = f'{kind}:{hours}'
            if label in pending or label in closed:
                continue
            item = enter(at, kind, sorted(ids), rows, states, ranked, macro)
            pending[label] = item
            opened[label] = item['peers']
    return closed, opened


def stats(kind, hours, scope, windows, due):
    sample = [(a, b, c, d) for a, b, c, d in windows if a is not None]
    n = len(sample)
    limited = n * 5 < len(windows) * 4
    row = dict(kind=kind, hours=hours, scope=scope, n=n, missed=len(windows)-n,
               nextDue=iso(due) if due else None, grade='building' if n < MIN_WINDOWS else 'limited')
    if n < MIN_WINDOWS or limited:
        return row
    direction = DIRECTION.get(kind)
    moves, bitcoin, controls, drawdowns = zip(*sample)
    row.update(median=median(moves), btc=median(bitcoin), control=median(controls),
               worst=min(drawdowns), wins=sum(a > b for a, b in zip(moves, bitcoin)),
               edge=median(a-c for a, c in zip(moves, controls)), grade='descriptive')
    if direction:
        misses = [direction*(a-b) <= 0 for a, b in zip(moves, bitcoin)]
        row.update(falseSignals=sum(misses), recentFalse=sum(misses[-10:]))
        if n >= 20 and all(sum(direction*(a-b) <= 0 and direction*(a-c) <= 0
                               for a, b, c, _ in block) >= 6 for block in (sample[-20:-10], sample[-10:])):
            row['grade'] = 'weakened'
    return row


def summary(db, state, macro):
    # Latest 90 independent windows per scope. The full index remains available privately.
    groups = {tuple(r) for r in db.execute('SELECT DISTINCT kind,hours,scope FROM results')}
    deadlines = {}
    for label, item in state.get('pending', {}).items():
        kind, hours = label.split(':')
        for scope in item['groups']:
            key = (kind, int(hours), scope)
            deadlines[key] = item['start'] + int(hours)*3600
            groups.add(key)
    current = {k + '/' + x['tone'] for k, x in (macro or {}).get('indices', {}).items() if x['nominal']}
    for key in sorted(groups):
        scope = key[2]
        if '/' in scope and scope not in current:
            continue
        rows = list(db.execute('''SELECT move,btc,control,drawdown FROM results
            WHERE kind=? AND hours=? AND scope=? ORDER BY start DESC LIMIT 90''', key))
        yield stats(*key, rows[::-1], deadlines.get(key))


SOCIAL_PATH = '/run/orbit-social/hour.json'
SOCIAL_IDS = {'bitcoin', 'ethereum', 'solana', 'chainlink', 'bittensor', 'ripple',
              'dogecoin', 'cardano', 'aave', 'uniswap'}
SOCIAL_HOURS = (1, 24, 168)


def read_attention(at):
    """Treat the isolated collector as untrusted. Never block market collection."""
    try:
        fd = os.open(SOCIAL_PATH, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, 'rb') as stream:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            raw = stream.read(4097)
        if len(raw) > 4096:
            return None
        data = json.loads(raw)
        if (set(data) != {'version','updated','end','covered','progress','assets'}
                or any(type(data[k]) is not int for k in ('version','updated','end','progress'))
                or data['version'] != 1 or type(data['covered']) is not bool
                or not 0 <= at-data['updated'] <= 150 or data['end'] != at//3600*3600
                or data['updated'] < data['end'] or not 0 <= data['progress'] <= 24
                or not isinstance(data['assets'], dict) or set(data['assets']) - SOCIAL_IDS
                or (data['assets'] and (not data['covered'] or data['progress'] < 24))):
            return None
        for row in data['assets'].values():
            if (set(row) != {'authors','previous','baseline','concentrated'}
                    or type(row['authors']) is not int or not 5 <= row['authors'] <= 20000
                    or type(row['baseline']) not in (int, float) or not 5 <= row['baseline'] <= 20000
                    or row['baseline']*2 % 1 or type(row['concentrated']) is not bool
                    or (row['previous'] is not None and
                        (type(row['previous']) is not int or not 0 <= row['previous'] <= 20000))):
                return None
        return data
    except (OSError, ValueError, KeyError, TypeError, RecursionError, OverflowError):
        return None


def attention_kind(row, change, phase):
    if row['concentrated']:
        return 'concentrated'
    n, base, previous = row['authors'], row['baseline'], row['previous']
    if n >= 2*base:
        if phase == 'recovering':
            return 'recovery'
        if change is not None and abs(change) <= .5:
            return 'divergence'
        if change is not None and change >= 3:
            return 'overheat'
        return 'awakening'
    if (previous is not None and previous >= 2*base and n <= base
            and change is not None and change > 0):
        return 'cooling'
    return None


def attention_results(db, at, rows):
    """Measure from detection, never from a backdated hour or an early quote."""
    db.execute('DELETE FROM attention WHERE start<?', (at-90*DAY,))
    due = db.execute('''SELECT start,asset,hours,price,btc FROM attention
                        WHERE closed IS NULL AND start+3600*hours<=?''', (at,)).fetchall()
    for start, key, hours, price, btc in due:
        target = start + 3600*hours
        move = relative = None
        if at <= target + GRACE:
            if key not in rows or min(timestamp(rows[k]['last_updated']) for k in (key, BTC)) < target:
                continue
            ratio = rows[key]['current_price']/price
            move = 100*(ratio-1)
            if key != BTC:
                relative = 100*(ratio*btc/rows[BTC]['current_price']-1)
            if not math.isfinite(move) or (relative is not None and not math.isfinite(relative)):
                move = relative = None
        db.execute('''UPDATE attention SET closed=?,move=?,relative=?
                      WHERE start=? AND asset=? AND hours=?''', (at, move, relative, start, key, hours))
    groups = defaultdict(list)
    for kind, hours, key, closed, move, rel in db.execute(
            'SELECT kind,hours,asset,closed,move,relative FROM attention ORDER BY kind,hours'):
        groups[kind, hours].append((key, closed, move, rel))
    for (kind, hours), items in groups.items():
        moves = [m for _, _, m, _ in items if m is not None]
        relative = [r for _, _, _, r in items if r is not None]
        missed = sum(end is not None and m is None for _, end, m, _ in items)
        others = sum(key != BTC and end is not None for key, end, _, _ in items)
        result = dict(kind=kind, hours=hours, n=len(moves), missed=missed,
                      pending=len(items)-len(moves)-missed)
        if len(moves) >= MIN_WINDOWS and len(moves) >= 4*missed:
            result['median'] = median(moves)
            if len(relative) >= MIN_WINDOWS and 5*len(relative) >= 4*others:
                result.update(btc=median(relative), peers=len(relative))
        yield result


def attention(db, state, at, rows, states):
    data = read_attention(at)
    if not data and 'attention' not in state:
        return None, {}
    db.execute('''CREATE TABLE IF NOT EXISTS attention (
        start REAL, asset TEXT, kind TEXT, hours INTEGER, price REAL, btc REAL,
        closed REAL, move REAL, relative REAL, PRIMARY KEY(start,asset,hours))''')
    last = state.setdefault('attention', {})
    opened, current = {}, None
    if not data and at-last.get('end', at) >= 7200:
        last.clear()
    if data:
        end = data['end']
        current = dict(end=iso(end), covered=data['covered'], progress=data['progress'], signals={})
        if last.get('end') != end:
            prior = last.get('signals', {}) if last.get('end') == end-3600 else {}
            last.update(end=end, prior=prior, signals={}, checked=[])
        if at-end <= GRACE and timestamp(rows[BTC]['last_updated']) >= end:
            for key, item in data['assets'].items():
                if key in last['checked'] or key not in rows or timestamp(rows[key]['last_updated']) < end:
                    continue
                last['checked'].append(key)
                kind = attention_kind(item, rows[key].get(MOVE), states.get(key, {}).get('rotation'))
                if not kind:
                    continue
                last['signals'][key] = dict(kind=kind, authors=item['authors'], baseline=item['baseline'])
                if last['prior'].get(key, {}).get('kind') == kind:
                    continue
                opened[key] = kind
                db.executemany('INSERT INTO attention VALUES(?,?,?,?,?,?,NULL,NULL,NULL)',
                               [(at, key, kind, h, rows[key]['current_price'], rows[BTC]['current_price'])
                                for h in SOCIAL_HOURS])
        if data['covered'] and data['progress'] == 24:
            current['signals'] = {k: v for k, v in last['signals'].items() if k in rows and k in data['assets']}
    return dict(version=1, hour=current, windows=list(attention_results(db, at, rows))), opened


def update(db, at, stamp, coins, aligned, states, new, previous):
    row = db.execute("SELECT body FROM meta WHERE name='research'").fetchone()
    state = json.loads(row[0]) if row else dict(since=iso(at))
    if row and state['stamp'] == stamp:
        return state['report']
    # Preserve the exact source times. Exclude future quotes from prospective results.
    rows = {k: c for k, c in aligned.items() if timestamp(c['last_updated']) <= at}
    if BTC not in rows or len(rows) < 20:
        return None
    ctx = context(previous, at)
    # Neutral phases are explicit in the rotation family, absence means unmeasurable.
    ranked = ranks(rows, {k: s['rotation'] or 'neutral' for k, s in states.items()
                         if k in rows and 'rotation' in s})
    recovery = rebound(state, at, ranked)
    radar = orbit_radar.observe(db, state, at, rows, ranked)
    closed, opened = track(db, at, state, rows, states, new, ranked, ctx['macro'])
    study, evidence = orbit_observatory.update(db, state, at, rows, states, ranked, radar, ctx['macro'],
                                               closed, opened, enter, resolve)
    fields = ['last_updated', 'current_price', 'market_cap', 'total_volume',
              *(f'price_change_percentage_{p}_in_currency' for p in ('1h','24h','7d','30d'))]
    frame = dict(type='market', stamp=stamp, context=ctx, observatory=evidence, universe=[c['id'] for c in coins],
                 fields=fields, inputs={k: [c.get(f) for f in fields] for k, c in aligned.items()},
                 signals=states, events=new, ranks=ranked, recovery=recovery, radar=radar, opened=opened, closed=closed)
    social, episodes = attention(db, state, at, rows, states)
    frame['symbols'] = {c['id']: c.get('symbol') for c in coins[:100] if c['id'] in rows}
    if social and social['hour']:
        frame['socialKinds'] = {k: v['kind'] for k, v in social['hour']['signals'].items()}
    if episodes:
        frame['attention'] = episodes
    head = append(db, at, frame)
    seals = [dict(day=d, seq=s, hash=h, **json.loads(body)) for d, s, h, body in
             db.execute('SELECT * FROM seals ORDER BY day DESC LIMIT 90')]
    report = dict(version=1, since=state['since'], observed=iso(at), hash=head,
                  sequence=db.execute('SELECT max(seq) FROM ledger').fetchone()[0],
                  ranks=ranked, seals=seals, macro=ctx['macro'], recovery=recovery,
                  windows=list(summary(db, state, ctx['macro'])))
    previous_radar = state.get('report', {}).get('radar', {})
    report['radar'] = orbit_radar.publish(db, at, radar, previous_radar, seals)
    report['observatory'] = study
    if social:
        report['social'] = social
    state.update(stamp=stamp, report=report)
    db.execute("INSERT OR REPLACE INTO meta VALUES('research',?)", (encode(state),))
    return report
