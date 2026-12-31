"""Private TAO recovery only. No writes to the raw study or ordinary gap series."""
import time

import orbit_fragmentation as fragmentation
from orbit_spreads import MAX_AGE, SKEW, observe

CID = 'bittensor'
VENUES = ('Bitstamp', 'Coinbase')
LIMIT = 8
QUIET = 900


def initialize(db):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS tao_watch(slot INTEGER PRIMARY KEY, at INTEGER,
            coinbase INTEGER, bitstamp INTEGER, reason TEXT, anchor INTEGER, confirmed INTEGER);
        CREATE TABLE IF NOT EXISTS tao_calls(slot INTEGER, venue TEXT, at INTEGER, PRIMARY KEY(slot,venue));
        CREATE TABLE IF NOT EXISTS tao_pairs(slot INTEGER PRIMARY KEY, at INTEGER,
            first INTEGER, last INTEGER, low TEXT, high TEXT, bps REAL, source TEXT);
    """)


def recovery_start(db):
    """Only observed incidents. A missing notice is not evidence that transfers resumed."""
    trading, transfers = fragmentation.service_clocks(db, CID, False)
    times = []
    for row in trading + transfers:
        if row['basis'] == 'observed':
            if row['end'] is None:
                return None
            times.append(row['end'])
    for query in ('SELECT max(detected) FROM reopenings WHERE cid=?',
                  'SELECT max(t.at) FROM fragments JOIN ticks t USING(slot) WHERE cid=?'):
        at = db.execute(query, (CID,)).fetchone()[0]
        if at:
            times.append(at)
    return max(times, default=None)


def comparisons(db, limit=2):
    # A read-only view for this indicator. Never used by ranks, clocks or event returns.
    return [dict(r) for r in db.execute("""
        SELECT slot,at,first,last,low,high,bps,'slinky' AS source FROM gaps WHERE series=?
        UNION ALL SELECT slot,at,first,last,low,high,bps,source FROM tao_pairs
        ORDER BY slot DESC LIMIT ?""", (CID, limit))]


def confirmation(rows, anchor, threshold, step):
    if anchor is not None:
        for older, newer in zip(reversed(rows[1:]), reversed(rows[:-1])):
            if (older['first'] >= anchor and newer['first'] > older['last'] and
                    fragmentation.converged(older, newer['slot'], newer['at'], newer['bps'], threshold, step)):
                return newer['at']
    return None


def fresh(trades, earliest, now):
    # Multiple prices within one second cannot be ordered reliably.
    prices = {}
    for stamp, price in trades or ():
        if max(earliest, now-MAX_AGE) <= stamp <= now:
            if prices.setdefault(stamp, price) != price:
                prices[stamp] = None
    return sorted(((stamp, price) for stamp, price in prices.items() if price is not None), reverse=True)


def pair(tapes, earliest, now):
    """Newest compatible timestamps, independent of price or size of the spread."""
    left, right = (fresh(tapes.get(v), earliest, now) for v in VENUES)
    i = j = 0
    while i < len(left) and j < len(right):
        a, b = left[i], right[j]
        if abs(a[0]-b[0]) <= SKEW:
            feed = {}
            observe(feed, CID, [('USD', v, p, t) for v, (t, p) in zip(VENUES, (a, b))], now, False)
            return next(iter(feed[CID]['samples']), None)
        if a[0] > b[0]:
            i += 1
        else:
            j += 1
    return None


def used(db, now):
    return db.execute('SELECT count(*) FROM tao_calls WHERE at>=?', (now-3600,)).fetchone()[0]


def probe(db, slot, earliest, get, end):
    from orbit_venues import tape, trade_paths

    paths, tapes = trade_paths(CID), {}
    for index, venue in enumerate(VENUES):
        now = int(time.time())
        if now+3 >= end or db.execute("""SELECT 1 FROM cooldown WHERE source IN ('Bitstamp','Coinbase')
                                        AND until_at>?""", (now,)).fetchone():
            return 'paused', None
        # Reserve before I/O, even on timeout or restart. Never start a pair on one remaining call.
        with db:
            db.execute('BEGIN IMMEDIATE')
            if used(db, now)+2-index > LIMIT:
                return 'budget', None
            if not db.execute('INSERT OR IGNORE INTO tao_calls VALUES (?,?,?)', (slot, venue, now)).rowcount:
                return 'paused', None
        payload = get(venue, paths[venue])
        now = int(time.time())
        trades = tape(venue, payload, now)
        if trades is None:
            return venue+'_error', None
        if not fresh(trades, earliest, now):
            return venue+'_empty', None
        tapes[venue] = trades
    return 'rescue', pair(tapes, earliest, now)


def decide(db, slot, anchor, confirmed, verdict, sources, tapes, get, end, threshold, step):
    if verdict == 'verified':
        return 'slinky', None
    if (set(sources) != set(VENUES) or any(v['market'] != 'operational' or v['mode']
            or set(v['flags']) - {'unmatched'} or v.get('funding') == 'restricted' for v in sources.values())):
        return 'blocked', None
    if anchor is None:
        return 'inactive', None
    if confirmed:
        return 'done', None
    now = int(time.time())
    rows = comparisons(db, 1)
    prev = rows[0] if rows else None
    restricted = db.execute("""SELECT max(last) FROM (
        SELECT last FROM fragments WHERE cid=? UNION ALL SELECT last FROM price_only WHERE cid=?
    )""", (CID, CID)).fetchone()[0]
    earliest = max(anchor, prev['last']+1 if prev else 0, (restricted or 0)+1)
    if tapes:
        # A failed Slinky check remains failed. Only independently paired executions are eligible.
        return 'reuse', pair(tapes, earliest, now)
    if verdict != 'missing':
        return 'blocked', None
    follow_up = (prev and prev['first'] >= anchor and prev['bps'] < threshold
                 and prev['slot'] == slot-1 and 0 < now-prev['at'] <= step+90)
    last_call = db.execute('SELECT max(at) FROM tao_calls').fetchone()[0]
    if not follow_up and now-max(anchor, prev['at'] if prev else 0, last_call or 0) < QUIET:
        return 'waiting', None
    return probe(db, slot, earliest, get, end)


def follow(db, slot, seen, verdict, sources, tapes, get, end, threshold, step):
    anchor = recovery_start(db)
    prior = db.execute('SELECT anchor,confirmed FROM tao_watch ORDER BY slot DESC LIMIT 1').fetchone()
    confirmed = prior['confirmed'] if prior and prior['anchor'] == anchor else None
    if anchor and not confirmed:
        # Include already verified v5 observations on first activation.
        rows = comparisons(db, 2 if prior and prior['anchor'] == anchor else -1)
        confirmed = confirmation(rows, anchor, threshold, step)
    reason, match = decide(db, slot, anchor, confirmed, verdict, sources, tapes, get, end, threshold, step)
    now = int(time.time())
    if now >= end:
        return
    with db:
        if match and now-MAX_AGE <= match['from'] <= match['to'] <= now:
            db.execute('INSERT INTO tao_pairs VALUES (?,?,?,?,?,?,?,?)',
                       (slot, now, match['from'], match['to'], match['low'], match['high'], match['bps'], reason))
            confirmed = confirmation(comparisons(db), anchor, threshold, step)
        elif reason in ('reuse', 'rescue'):
            reason = 'unaligned'
        db.execute('INSERT INTO tao_watch VALUES (?,?,?,?,?,?,?)',
                   (slot, now, seen.get('Coinbase'), seen.get('Bitstamp'), reason, anchor, confirmed))


def summary(db, latest, now):
    row = db.execute('SELECT * FROM tao_watch WHERE slot=?', (latest,)).fetchone()
    counts = db.execute('SELECT count(*),count(coinbase),count(bitstamp) FROM tao_watch').fetchone()
    return dict(slot=latest, tracked=counts[0], calls=used(db, now),
                seen={v: dict(count=counts[i], at=row[v] if row else None)
                      for i, v in enumerate(('Coinbase','Bitstamp'), 1)},
                reason=row['reason'] if row else 'unchecked', anchor=row['anchor'] if row else None,
                confirmed=row['confirmed'] if row else None, recent=comparisons(db),
                added=db.execute('SELECT count(*) FROM tao_pairs').fetchone()[0],
                history=[dict(r) for r in db.execute('SELECT * FROM tao_pairs ORDER BY slot DESC LIMIT 12')])
