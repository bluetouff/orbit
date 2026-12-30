"""Private, read-only view over the bounded study. No market requests or price inference."""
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
    return recent(trading), recent(transfers)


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
    return recent(result)


def report(raw, db, cid, latest, finished, threshold, step):
    """Summarize only matched restricted gaps. Direction comes from the original slot, not a ticker."""
    trading, transfers = service_clocks(db, cid, finished)
    rows = db.execute('SELECT slot,first,last,bps FROM fragments WHERE cid=? ORDER BY slot', (cid,)).fetchall()
    active = rows[-1] if rows and rows[-1]['slot'] == latest else None
    data = dict(count=len(rows), current={k: active[k] for k in ('first','last','bps')} if active else None,
                summary=None, clocks=dict(trading=trading, transfers=transfers, convergence=[]))
    if not rows:
        return data
    data['clocks']['convergence'] = price_clocks(db, cid, finished, threshold, step)
    originals = {r['slot']: r for r in raw.execute(
        'SELECT slot,at,low,high,bps FROM gaps WHERE series=?', (cid,))}
    sides = dict.fromkeys(VENUES, 0)
    for row in rows:
        match = originals.get(row['slot'])
        if (not match or match['bps'] != row['bps'] or match['bps'] < threshold
                or {match['low'], match['high']} != set(VENUES)):
            return data  # never infer a direction from a missing or inconsistent raw observation
        sides[match['high']] += 1
    latest_match = originals[rows[-1]['slot']]
    values = [r['bps'] for r in rows]
    data['summary'] = dict(at=latest_match['at'], high=latest_match['high'], low=latest_match['low'],
                           bps=values[-1], high_counts=sides, maximum=max(values),
                           median=round(statistics.median(values), 5))
    return data
