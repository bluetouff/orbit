"""Dated Orbit radar. Operates exclusively on the collector's aligned observations."""
from collections import defaultdict
import datetime as dt
import hashlib
import json
import math
import re
from statistics import median, quantiles
import zlib

from orbit_health import timestamp

DAY = 86400
HOUR = 3600
MAX_GAP = 600
BTC = 'bitcoin'
MOVE = 'price_change_percentage_24h_in_currency'
WEEK = 'price_change_percentage_7d_in_currency'

# Disjoint editorial samples reviewed against CoinGecko category memberships
# on 2026-12-12. IDs only. See the user guide for the links and exclusions.
BASKETS = {
    'ai': ('bittensor', 'fetch-ai', 'render-token', 'akash-network', 'near', 'virtual-protocol', 'venice-token'),
    'defi': ('uniswap', 'aave', 'morpho', 'curve-dao-token', 'jupiter-exchange-solana',
             'compound-governance-token', 'pancakeswap-token', 'pendle', 'lido-dao', 'raydium'),
    'l1': ('ethereum', 'binancecoin', 'solana', 'cardano', 'avalanche-2', 'sui', 'tron', 'aptos', 'the-open-network'),
    'l2': ('arbitrum', 'optimism', 'starknet', 'mantle', 'polygon-ecosystem-token', 'blockstack'),
    'rwa': ('ondo-finance', 'xdce-crowd-sale', 'origintrail', 'quant-network'),
    'infra': ('chainlink', 'the-graph', 'filecoin', 'pyth-network'),
    'memes': ('dogecoin', 'shiba-inu', 'pepe', 'dogwifcoin', 'bonk', 'floki', 'spx6900', 'official-trump'),
}


def iso(at):
    return dt.datetime.fromtimestamp(at, dt.timezone.utc).isoformat()


def market(rows):
    btc = rows[BTC].get(MOVE)
    moves = [c[MOVE] for key, c in rows.items() if key != BTC and c.get(MOVE) is not None]
    n = len(moves)
    if n < 20 or btc is None or btc <= -100:
        return None
    up, down = sum(m > 0 for m in moves), sum(m < 0 for m in moves)
    ahead = sum(m > btc for m in moves)
    q1, mid, q3 = quantiles(moves, method='inclusive')
    if mid <= -5 and down * 5 >= n * 4:
        mode = 'stress'
    elif btc > 0 and ahead * 4 <= n:
        mode = 'bitcoin'
    elif up * 3 >= 2*n:
        mode = 'broad'
    elif q3-q1 >= 5 and min(up, down) * 4 >= n:
        mode = 'split'
    else:
        mode = 'mixed'
    return dict(mode=mode, n=n, up=up, down=down, ahead=ahead, median=mid, spread=q3-q1, btc=btc)


def sectors(rows, ranked):
    """Rank the same members across two disjoint BTC-relative periods."""
    result = []
    for key, basket in BASKETS.items():
        ids = [cid for cid in basket if cid in ranked]
        item = dict(key=key, ids=ids, size=len(basket), ahead=None, now=None, before=None,
                    rank=None, prior=None)
        if len(ids) >= 3 and 5*len(ids) >= 3*len(basket):
            day = [ranked[cid]['relative'] for cid in ids]
            first = [100 * ((100+rows[cid][WEEK]) / (100+rows[BTC][WEEK])
                            * (100+rows[BTC][MOVE]) / (100+rows[cid][MOVE]) - 1) for cid in ids]
            item.update(now=median(day), before=median(first), ahead=sum(x > 0 for x in day))
        result.append(item)
    available = [item for item in result if item['now'] is not None]
    for item in available:
        for period, label in (('now','rank'), ('before','prior')):
            item[label] = 1 + sum(other[period] > item[period] for other in available)
    return sorted(result, key=lambda x: (x['rank'] or 99, x['key']))


def unpack(row):
    seq, at, prev, digest, body = row
    raw = zlib.decompress(body)
    if hashlib.sha256(bytes.fromhex(prev) + raw).hexdigest() != digest:
        raise ValueError('Archive integrity check failed')
    frame = json.loads(raw)
    if frame['at'] != at or frame['seq'] != seq:
        raise ValueError('Archive time mismatch')
    return frame


def step(hits, ids, at, ranked, quotes, previous=None):
    """One crossing per member per wave. Keep the final quote when a crossing ends."""
    for cid in ids:
        hit = hits.get(cid)
        if hit and hit['status'] != 'live':
            continue
        r = ranked.get(cid)
        if hit and (not r or at-hit['last'] > MAX_GAP):
            hit['status'] = 'interrupted'
            continue
        if not r:
            if previous is not None:
                previous.pop(cid, None)
            continue
        price, btc = quotes[cid], quotes[BTC]
        if not hit:
            prior = previous.get(cid) if previous is not None else None
            if previous is not None:
                previous[cid] = (at, price, btc, r['relative'])
            if r['relative'] <= .5 + 1e-10:
                continue
            # Keep the trailing window's old denominator fixed. If that path
            # doesn't cross, rolling the base was necessary for the crossing.
            base = None
            if (prior and 0 < at-prior[0] <= MAX_GAP and price[0] > prior[1][0]
                    and btc[0] > prior[2][0]):
                fixed = (100+prior[3]) * (price[1]/prior[1][1]) / (btc[1]/prior[2][1])
                base = fixed <= 100.5 + 1e-10
            hits[cid] = dict(start=at, last=at, asset=price, btc=btc, asset_at=price[0],
                             btc_at=btc[0], status='live', change=None, peak=0, base=base)
            continue
        if price[0] <= hit['asset_at'] or btc[0] <= hit['btc_at']:
            continue
        relative = 100*((price[1]/hit['asset'][1])/(btc[1]/hit['btc'][1])-1)
        hit['change'] = relative if math.isfinite(relative) and -100 < relative <= 100000 else None
        if hit['change'] is not None:
            hit['peak'] = max(hit['peak'], relative)
        hit.update(last=at, asset_at=price[0], btc_at=btc[0])
        if r['relative'] <= .5 + 1e-10:
            hit['status'] = 'failed' if at - hit['start'] <= HOUR else 'ended'


def wave(db, state, at, rows, ranked):
    pool = state.get('decline')
    if not pool:
        state.pop('watch', None)
        return None
    start, ids = pool['start'], pool['ids']
    watch = state.get('watch', {})
    if watch.get('start') != start or 'prior' not in watch:
        watch = state['watch'] = dict(start=start, hits={}, prior={})
        # On upgrade resume the live v1 wave from original observations only.
        if start < at:
            for row in db.execute('SELECT * FROM ledger WHERE at>=? AND at<? ORDER BY at,seq', (start, at)):
                frame = unpack(row)
                if frame['type'] == 'market':
                    quotes = {k: (timestamp(c[0]), c[1]) for k, c in frame['inputs'].items()}
                    step(watch['hits'], ids, frame['at'], frame['ranks'], quotes, watch['prior'])
    hits = state['watch']['hits']
    quotes = {k: (timestamp(c['last_updated']), c['current_price']) for k,c in rows.items()}
    step(hits, ids, at, ranked, quotes, watch['prior'])
    covered = [k for k in ids if k in ranked]
    above = sum(ranked[k]['relative'] > .5 + 1e-10 for k in covered)
    thin = above*10 < len(covered) if len(covered)*5 >= len(ids)*4 and above else None
    return dict(start=iso(start), size=len(ids), covered=len(covered), above=above, thin=thin,
                hits=[dict(id=k, start=iso(h['start']), last=iso(h['last']), status=h['status'],
                           change=h['change']) for k,h in sorted(hits.items(), key=lambda x: (x[1]['start'], x[0]))])


def observe(db, state, at, rows, ranked):
    return dict(version=1, market=market(rows), sectors=sectors(rows,ranked),
                wave=wave(db,state,at,rows,ranked))


def historical(frame, digest):
    """Self-contained view. Never combine historic IDs with current labels or prices."""
    active = defaultdict(list)
    for cid, signals in frame['signals'].items():
        if cid == BTC or cid not in frame['inputs'] or timestamp(frame['inputs'][cid][0]) > frame['at']:
            continue
        for kind in signals.values():
            if kind:
                active[kind].append(cid)
    radar = frame.get('radar') or {}
    pool = radar.get('wave')
    return dict(at=iso(frame['at']), seq=frame['seq'], hash=digest,
                market=radar.get('market'), sectors=radar.get('sectors', []),
                wave=wave_counts(pool), active={k:sorted(ids) for k,ids in active.items()})


def wave_counts(pool):
    if pool is None:
        return None
    return dict(size=pool['size'], covered=pool['covered'], above=pool['above'],
                crossed=len(pool['hits']), failed=sum(h['status']=='failed' for h in pool['hits']))


def last_market(db, start, end, inclusive=False):
    query = ('SELECT * FROM ledger WHERE at>=? AND at<=? ORDER BY at DESC,seq DESC' if inclusive else
             'SELECT * FROM ledger WHERE at>=? AND at<? ORDER BY at DESC,seq DESC')
    for row in db.execute(query, (start, end)):
        frame = unpack(row)
        if frame['type'] == 'market':
            return historical(frame, row[3])


def digest_text(day, totals, close):
    """Source-bound daily summary. The data in the closing frame controls all statements."""
    events = sum(totals['events'].values())
    n, gaps = totals['collections'], totals['gaps']
    observations = 'relevé' if n == 1 else 'relevés'
    episodes = 'nouvel épisode' if events == 1 else 'nouveaux épisodes'
    failures = 'échec de collecte' if gaps == 1 else 'échecs de collecte'
    fr = [f'{day} UTC · Orbit a enregistré {n} {observations}, {events} {episodes} et {gaps} {failures}.']
    en = [f"{day} UTC · Orbit recorded {n} market observation{'s' if n != 1 else ''}, "
          f"{events} new episode{'s' if events != 1 else ''} and {gaps} collection failure{'s' if gaps != 1 else ''}."]
    if close:
        clock = close['at'][11:19]
        fr.append(f'Dernier relevé à {clock} UTC.')
        en.append(f'Last observation at {clock} UTC.')
        m = close['market']
        if m:
            fr.append(f"Sur 24 h, la hausse en dollars concerne {m['up']} actifs sur {m['n']}. "
                      f"Le nombre d’actifs devant le BTC atteint {m['ahead']}.")
            en.append(f"Over 24 hours, {m['up']} of {m['n']} assets gained in USD and {m['ahead']} outperformed BTC.")
        leaders = [item for item in close['sectors'] if item['rank'] == 1]
        if leaders and sum(x['rank'] is not None for x in close['sectors']) >= 2:
            labels = dict(ai='AI', defi='DeFi', l1='Layer 1', l2='Layer 2', rwa='RWA',
                          infra='Infrastructure', memes='Memecoins')
            names = ', '.join(labels[item['key']] for item in leaders)
            perf = format(leaders[0]['now'], '.2f')
            if leaders[0]['now'] <= 0:
                fr.append(f"Aucun panier classé ne dépasse le BTC sur 24 h. Meilleure médiane pour {names.replace('AI','IA')} à {perf.replace('.',',')} %.")
                en.append(f"No ranked basket beat BTC over 24 hours. {names} recorded the best median at {perf}%.")
            else:
                fr.append(f"En tête face au BTC sur 24 h, {names.replace('AI','IA')} avec une médiane de {perf.replace('.',',')} %.")
                en.append(f"Leading baskets against BTC over 24 hours include {names} with a median of {perf}%.")
        wave = close['wave']
        if wave and wave['crossed']:
            fr.append(f"La vague suivie compte {wave['crossed']} franchissements et {wave['failed']} faux départs.")
            en.append(f"The tracked wave has {wave['crossed']} crossings and {wave['failed']} false starts.")
    return dict(fr=' '.join(fr), en=' '.join(en))


def bubble_rows(frame):
    """Project dated 24h observations only. Never resolve a historical ID against today's market."""
    fields = frame.get('fields', [])
    inputs = frame.get('inputs', {})
    if MOVE not in fields or 'last_updated' not in fields or BTC not in inputs:
        return []
    i, j = fields.index(MOVE), fields.index('last_updated')
    at = frame['at']
    btc = timestamp(inputs[BTC][j])
    if btc is None or not 0 <= at-btc <= MAX_GAP or inputs[BTC][i] is None or inputs[BTC][i] <= -100:
        return []
    wave = (frame.get('radar') or {}).get('wave') or {}
    quality = (frame.get('observatory') or {}).get('quality', {})
    reversals = {}
    for hit in wave.get('hits', []):
        key = hit['id']
        if hit['status'] == 'failed':
            reversals[key] = 'failed'
        elif hit['status'] == 'live' and quality.get(key, {}).get('phase') in ('confirmed', 'weakening'):
            reversals[key] = quality[key]['phase']
    rows = []
    for key in frame.get('universe', [])[:100]:
        if key not in inputs:
            continue
        row = inputs[key]
        observed, move = timestamp(row[j]), row[i]
        if (observed is None or not 0 <= at-observed <= MAX_GAP or abs(btc-observed) > 60
                or type(move) not in (int, float) or not math.isfinite(move) or move < -100):
            continue
        symbol = frame.get('symbols', {}).get(key)
        if not isinstance(symbol, str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,19}', symbol):
            symbol = None
        social = frame.get('socialKinds', frame.get('attention', {})).get(key)
        rows.append([key, symbol, move, iso(observed), reversals.get(key), social])
    return rows if len(rows) >= 2 and any(r[0] == BTC for r in rows) else []


def publish(db, at, current, previous, seals):
    """Keep finalized summaries independent of the current ranking and watchlists."""
    cached = {r['day']:r for r in previous.get('reports', [])}
    reports = []
    for seal in seals[:30]:
        day = seal['day']
        old = cached.get(day)
        if old and old['hash'] == seal['hash']:
            reports.append(old)
            continue
        start = timestamp(day+'T00:00:00Z')
        close = last_market(db,start,start+DAY)
        reports.append(dict(day=day, hash=seal['hash'], close=close, **digest_text(day,seal,close)))
    # Closed UTC hours allow a useful replay before the first full day.
    hours = []
    existing = {int(timestamp(x['at'])//HOUR):x for x in previous.get('hours', [])}
    for hour in range(int(at//HOUR)-1, int(at//HOUR)-25, -1):
        snapshot = existing.get(hour) or last_market(db, hour*HOUR, (hour+1)*HOUR)
        if snapshot:
            if 'bubbles' not in snapshot:
                row = db.execute('SELECT * FROM ledger WHERE seq=?', (snapshot['seq'],)).fetchone()
                if not row or row[3] != snapshot['hash']:
                    raise ValueError('Hourly archive mismatch')
                frame = unpack(row)
                snapshot = dict(snapshot, bubbles=bubble_rows(frame) if snapshot['market'] else [])
            hours.append(snapshot)
    today = json.loads(db.execute("SELECT body FROM meta WHERE name='utc_day'").fetchone()[0])
    now = {**current, 'at':iso(at), 'wave':wave_counts(current['wave'])}
    return dict(current, hours=hours, reports=reports, preview=digest_text(iso(at)[:10],today,now))
