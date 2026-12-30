"""Private, read-only view over the bounded study. No market requests or price inference."""
from bisect import bisect_left, insort
import json
import statistics

VENUES = ('Coinbase', 'Bitstamp')


def interval(venue, start, end, basis, finished, interrupted=False):
    state = ('measured' if end is not None else 'interrupted' if interrupted else
             'censored' if finished else 'pending')
    return dict(venue=venue, start=start, end=end, basis=basis, status=state,
                seconds=end-start if end is not None else None)


def recent(rows):
    # Keep a pending condition visible even if the other venue changed frequently.
    return sorted(rows, key=lambda x: (x['status'] == 'pending', x['start']), reverse=True)[:12]


def service_clocks(db, cid, finished):
    """Match like endpoints. Never use detection minus announcement as downtime."""
    trading, transfers = [], []
    halted, frozen, published = {}, {}, {}
    disrupted = {}
    resumptions = {(r['venue'], r['slot']): r['trade'] for r in db.execute(
        'SELECT venue,slot,trade FROM reopenings WHERE cid=?', (cid,))}
    for row in db.execute('''SELECT c.slot,t.at,c.detail FROM checks c JOIN ticks t USING(slot)
                             WHERE c.cid=? ORDER BY c.slot''', (cid,)):
        at = row['at']
        for venue, info in json.loads(row['detail']).items():
            if 'market' not in info:  # no v2 guesses from superseded incident titles
                continue
            if info['market'] == 'halted':
                halted.setdefault(venue, at)
            trade = resumptions.get((venue, row['slot']))
            if trade and venue in halted and halted[venue] < trade <= at:
                trading.append(interval(venue, halted.pop(venue), trade, 'observed', finished))

            # v3 Bitstamp recorded enabled wallets implicitly after a complete check.
            funding = info.get('funding')
            if funding is None:
                flags = set(info['flags'])
                if flags & {'deposit', 'withdrawal', 'transfers'}:
                    funding = 'restricted'
                elif venue == 'Bitstamp' and not flags & {'unknown', 'incident'}:
                    funding = 'enabled'
            if funding == 'restricted':
                frozen.setdefault(venue, at)
                if venue == 'Coinbase':
                    for notice in info['notices']:
                        if 'transfers' in notice['flags']:
                            disrupted[notice['ref']] = at
            elif funding == 'enabled' and venue in frozen:
                if venue == 'Coinbase':
                    # A different (or older) alert cannot clear this restriction.
                    for notice in info['notices']:
                        end = notice.get('windows', {}).get('transfers', [None, None])[1]
                        if end and disrupted.get(notice['ref'], at) < end <= at:
                            disrupted.pop(notice['ref'])
                if venue != 'Coinbase' or not disrupted:
                    transfers.append(interval(venue, frozen.pop(venue), at, 'observed', finished))
            for notice in info['notices']:
                for service, (start, end) in notice.get('windows', {}).items():
                    if end and 0 < start < end <= at:
                        published[service, venue, start] = end
    for target, pending in ((trading, halted), (transfers, frozen)):
        target.extend(interval(v, start, None, 'observed', finished) for v, start in pending.items())
    # Dated announcements may cover a completed incident predating the first check.
    # Never substitute an announced recovery for an open observed restriction.
    for (service, venue, start), end in published.items():
        target = trading if service == 'trading' else transfers
        if not any(r['venue'] == venue and r['start'] <= end and (r['end'] or end) >= start for r in target):
            target.append(interval(venue, start, end, 'announced', finished))
    return trading, transfers


def converged(previous, slot, at, bps, threshold, step):
    return (previous is not None and bps < threshold and previous['bps'] < threshold
            and slot == previous['slot']+1 and 0 < at-previous['at'] <= step+90)


def price_clocks(db, cid, finished, threshold, step):
    """A fragmentation episode starts at the first qualifying gap, even without a halt."""
    events = db.execute('''SELECT slot,at,bps,kind FROM (
        SELECT slot,at,bps,'ordinary' AS kind FROM gaps WHERE series=?
        UNION ALL SELECT slot,t.at,p.bps,'price' FROM price_only p JOIN ticks t USING(slot) WHERE p.cid=?
        UNION ALL SELECT slot,t.at,f.bps,'fragment' FROM fragments f JOIN ticks t USING(slot) WHERE f.cid=?
        UNION ALL SELECT slot,at,NULL,'halt' FROM transitions WHERE cid=? AND market='halted'
        ) ORDER BY slot''', (cid, cid, cid, cid))
    result, start, prev = [], None, None
    for row in events:
        if row['kind'] == 'halt':
            if start is not None:
                result.append(interval('pair', start, None, 'observed', finished, interrupted=True))
            start = prev = None
            continue
        if row['kind'] == 'fragment' and start is None:
            start = row['at']
        if start is not None and converged(prev, row['slot'], row['at'], row['bps'], threshold, step):
            result.append(interval('pair', start, row['at'], 'observed', finished))
            start = None
        prev = row
    if start is not None:
        result.append(interval('pair', start, None, 'observed', finished))
    return result


HOURS = (1, 6, 24)
GRACE = 600
MIN_HISTORY = 24
TIMELINE_LIMIT = 16


def milestones(db, cid, trading, transfers, convergence):
    """Use the detection clock. Repeated samples and simultaneous venue flags are not extra events."""
    seen = {}

    def add(at, kind, venue):
        key = at, kind
        seen[key] = venue if seen.get(key, venue) == venue else 'pair'

    for rows, opening, closing in ((trading, 'halt', None), (transfers, 'lock', 'restore'),
                                    (convergence, 'split', 'converged')):
        for row in rows:
            if row['basis'] != 'observed':
                continue
            add(row['start'], opening, row['venue'])
            if closing and row['end']:
                add(row['end'], closing, row['venue'])
    # May have a confirmed execution without an observed start of the halt.
    for row in db.execute('SELECT venue,detected FROM reopenings WHERE cid=?', (cid,)):
        add(row['detected'], 'resume', row['venue'])
    return [dict(at=at, kind=kind, venue=seen[at, kind]) for at, kind in sorted(seen)]


def reactions(raw, cid, events, now, end):
    """Compare moves to the same asset's earlier completed windows, using only existing quotes."""
    if not events:
        return {}
    quotes = raw.execute('''SELECT t.at,q.observed,q.btc_at,q.price,q.btc FROM quotes q JOIN ticks t USING(slot)
        WHERE q.cid=? AND t.at<=? AND q.observed<=t.at AND q.btc_at<=t.at
          AND abs(q.observed-q.btc_at)<=60 AND q.price>0 AND q.btc>0 ORDER BY t.at,q.slot''',
                         (cid, min(now, end-1))).fetchall()
    received = [q['at'] for q in quotes]

    def first(due, btc_due):
        cutoff = min(due, btc_due)+GRACE
        for i in range(bisect_left(received, max(due, btc_due)), len(quotes)):
            q = quotes[i]
            if q['at'] > cutoff:
                break
            if q['observed'] >= due and q['btc_at'] >= btc_due:
                return q
        return None

    def change(a, b):
        return round(100*(b['price']/a['price']-1), 5)

    anchors = {}
    groups = {}
    for event in events:
        at = event['at']
        if at not in anchors:
            anchors[at] = first(at, at)
        event['base'] = anchors[at]['observed'] if anchors[at] else None
        groups.setdefault(event['kind'], []).append(event)

    # All endpoints must already have been received before the event being scored.
    # A repeated snapshot contributes at most one start to the reference.
    for hours in HOURS:
        h, delay = str(hours), hours*3600
        reference, used = [], set()
        for q in quotes:
            if q['at']+delay-GRACE >= events[-1]['at']:
                break
            if q['observed'] in used or q['at']-min(q['observed'], q['btc_at']) > GRACE:
                continue
            used.add(q['observed'])
            future = first(q['observed']+delay, q['btc_at']+delay)
            if future and future['at'] < events[-1]['at']:
                reference.append((future['at'], abs(change(q, future))))
        reference.sort()
        history = []
        for event in events:
            at = event['at']
            while len(history) < len(reference) and reference[len(history)][0] < at:
                insort(history, reference[len(history)][1])
            base = anchors[at]
            if not base:
                status = ('censored' if at+delay >= end else 'pending' if now < min(at+GRACE, end) else 'missing')
                event[h] = dict(status=status)
                continue
            due, btc_due = base['observed']+delay, base['btc_at']+delay
            future = first(due, btc_due)
            if not future:
                status = ('censored' if max(due, btc_due) >= end else
                          'pending' if now < min(min(due, btc_due)+GRACE, end) else 'missing')
                event[h] = dict(status=status)
                continue
            relative = None if cid == 'bitcoin' else round(
                100*((future['price']/base['price'])/(future['btc']/base['btc'])-1), 5)
            n = len(history)
            event[h] = dict(status='measured', at=future['observed'], usd=change(base, future),
                            vs_btc=relative, n=n, p90=history[(9*n-1)//10] if n >= MIN_HISTORY else None)

    impact = {}
    for kind, group in groups.items():
        impact[kind] = {}
        for h in map(str, HOURS):
            samples = [e[h] for e in group]
            values = [x for x in samples if x['status'] == 'measured']
            ranked = [x for x in values if x['p90'] is not None]
            counts = {k: sum(x['status'] == k for x in samples) for k in ('pending', 'missing', 'censored')}
            impact[kind][h] = dict(**counts, n=len(values), ranked=len(ranked),
                                   unusual=sum(abs(x['usd']) > x['p90'] for x in ranked),
                                   median=round(statistics.median(x['usd'] for x in values), 5) if values else None)
    return impact


def report(raw, db, cid, latest, now, end, threshold, step):
    """Summarize only matched restricted gaps. Direction comes from the original slot, not a ticker."""
    finished = now >= end
    trading, transfers = service_clocks(db, cid, finished)
    rows = db.execute('SELECT slot,first,last,bps FROM fragments WHERE cid=? ORDER BY slot', (cid,)).fetchall()
    active = rows[-1] if rows and rows[-1]['slot'] == latest else None
    convergence = price_clocks(db, cid, finished, threshold, step) if rows else []
    events = milestones(db, cid, trading, transfers, convergence)
    impact = reactions(raw, cid, events, now, end)
    data = dict(count=len(rows), current={k: active[k] for k in ('first','last','bps')} if active else None,
                summary=None, clocks=dict(trading=recent(trading), transfers=recent(transfers),
                                          convergence=recent(convergence)),
                timeline=events[::-1][:TIMELINE_LIMIT], impact=impact)
    if not rows:
        return data
    originals = {r['slot']: r for r in raw.execute(
        'SELECT slot,at,low,high,bps FROM gaps WHERE series=?', (cid,))}
    sides = dict.fromkeys(VENUES, 0)
    by_start = {row['at']: row['slot'] for row in db.execute(
        'SELECT t.at,slot FROM fragments JOIN ticks t USING(slot) WHERE cid=?', (cid,))}
    for row in rows:
        match = originals.get(row['slot'])
        if (not match or match['bps'] != row['bps'] or match['bps'] < threshold
                or {match['low'], match['high']} != set(VENUES)):
            return data  # never infer a direction from a missing or inconsistent raw observation
        sides[match['high']] += 1
    for event in data['timeline']:
        if event['kind'] == 'split':
            match = originals[by_start[event['at']]]
            event.update(high=match['high'], bps=match['bps'])
    latest_match = originals[rows[-1]['slot']]
    values = [r['bps'] for r in rows]
    data['summary'] = dict(at=latest_match['at'], high=latest_match['high'], low=latest_match['low'],
                           bps=values[-1], high_counts=sides, maximum=max(values),
                           median=round(statistics.median(values), 5))
    return data
