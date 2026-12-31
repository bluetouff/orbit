#!/usr/bin/env python3
"""Read-only, bounded summary of a private Orbit v5/v6 report supplied on stdin."""
import datetime as dt
import json
import sys


NAMES = {'bitcoin': 'BTC', 'ethereum': 'ETH', 'solana': 'SOL', 'chainlink': 'LINK', 'bittensor': 'TAO',
         'dex:ethereum': 'ETH/USDC', 'dex:chainlink': 'LINK/USDC'}
LABELS = {
    'verified': 'vérifié', 'blocked': 'exclu', 'unverified': 'non contrôlé', 'missing': 'sans relevé',
    'unaligned': 'transactions décalées', 'reused': 'transaction réutilisée', 'expired': 'transaction expirée',
    'price_only': 'prix seuls', 'fragmented': 'écart sous restriction', 'Coinbase': 'Coinbase', 'Bitstamp': 'Bitstamp', 'pair': 'paire',
    'operational': 'ouvert', 'restricted': 'restreint', 'unknown': 'inconnu', 'halted': 'suspendu',
    'stale': 'cours ancien', 'unmatched': 'prix non retrouvé', 'monitoring': 'reprise sous surveillance',
    'incident': 'incident', 'deposit': 'dépôts suspendus', 'withdrawal': 'retraits suspendus',
    'transfers': 'transferts perturbés', 'limit_only': 'ordres limites', 'post_only': 'ordres passifs',
    'cancel_only': 'annulations seules', 'auction_mode': 'enchères', 'no_price': 'prix absent des transactions',
    'outside_window': 'prix hors fenêtre de 60 s', 'later_only': 'prix observé après réception',
    'invalid': 'réponse invalide', 'unavailable': 'flux indisponible', 'empty': 'aucune transaction',
    'not_checked': 'contrôle non lancé, aucune paire Slinky comparable',
    'matched': 'prix retrouvé', 'latest': 'transactions consultées',
    'halt': 'Cotation suspendue', 'resume': 'Reprise confirmée', 'split': 'Début de fragmentation',
    'lock': 'Transferts perturbés', 'restore': 'Transferts rétablis', 'converged': 'Prix rapprochés',
    'pending': 'en attente', 'censored': 'hors fenêtre', 'interrupted': 'nouvelle suspension',
}
RECOVERY = {
    'trading': 'reprise des échanges à confirmer', 'transfers': 'transferts à rétablir',
    'watch': 'sous surveillance', 'unknown': 'contrôle incomplet',
    'missing': 'comparaison indisponible', 'wide': 'écart ≥ 10 pb',
    'waiting': 'en attente de deux relevés après reprise', 'first': 'premier relevé sous 10 pb · 1/2',
    'confirmed': 'retour confirmé · 2/2 sous 10 pb',
}
TAO = {
    'slinky': 'Slinky vérifié', 'reuse': 'transactions réutilisées', 'rescue': 'secours direct',
    'done': 'secours arrêté après confirmation', 'inactive': 'hors suivi de reprise',
    'unchecked': 'diagnostic indisponible', 'blocked': 'contrôles incompatibles',
    'waiting': 'temporisation', 'budget': 'quota insuffisant', 'paused': 'pause fournisseur ou fin de collecte',
    'unaligned': 'aucune paire admissible', 'Bitstamp_error': 'flux Bitstamp indisponible ou invalide',
    'Coinbase_error': 'flux Coinbase indisponible ou invalide', 'Bitstamp_empty': 'aucune nouvelle exécution Bitstamp exploitable',
    'Coinbase_empty': 'aucune nouvelle exécution Coinbase exploitable',
}


def validate_tao(s, report):
    """Reject inconsistent direct evidence before printing any recovery state."""
    w, q = s['tao'], s['quality']
    start, now, slots = report['start'], report['at'], report['slots']
    def bounded(x, maximum, minimum=0):
        return type(x) is int and minimum <= x <= maximum
    if (w['reason'] not in TAO or not bounded(w['calls'], 8) or not bounded(w['tracked'], slots)
            or not bounded(w['added'], w['tracked']) or w['added']+s['verified_count'] > slots
            or (not bounded(w['slot'], report['expected']-1) if slots else w['slot'] is not None)
            or len(w['history']) != min(w['added'], 12)
            or len(w['recent']) != min(w['added']+s['verified_count'], 2)):
        raise ValueError
    venues = {'Coinbase', 'Bitstamp'}
    for name in venues:
        x = w['seen'][name]
        if not bounded(x['count'], w['tracked']) or (x['at'] is not None and
                (not x['count'] or not bounded(x['at'], now, start-300))):
            raise ValueError
    anchor = w['anchor']
    if anchor is not None:
        clocks = s['fragmentation']['clocks']
        markers = [x['end'] for k in ('trading', 'transfers') for x in clocks[k] if x['basis'] == 'observed']
        markers += [x['detected'] for x in s['reopenings']]
        markers += [x['start'] for x in clocks['convergence']]
        if not markers or None in markers or not bounded(anchor, now, max(start, *markers)):
            raise ValueError
    if w['confirmed'] is not None and (not anchor or not bounded(w['confirmed'], now, anchor+1)):
        raise ValueError
    fields = ('slot', 'at', 'first', 'last', 'low', 'high', 'bps')
    merged = [dict({k:x[k] for k in fields}, source='slinky') for x in s['verified'][:2]] + w['history']
    if sorted(merged, key=lambda x: -x['slot'])[:2] != w['recent']:
        raise ValueError
    for rows in (w['history'], w['recent']):
        for i, x in enumerate(rows):
            if (not bounded(x['slot'], w['slot']) or not bounded(x['at'], now, start+x['slot']*300)
                    or not bounded(x['first'], x['at'], x['at']-300)
                    or not bounded(x['last'], min(x['first']+60,x['at']), x['first'])
                    or type(x['bps']) not in (int,float) or not 0 <= x['bps'] <= 10000
                    or {x['low'],x['high']} != venues or (rows is w['history'] and x['source'] not in ('reuse','rescue'))
                    or (i and (x['slot'] >= rows[i-1]['slot'] or x['at'] >= rows[i-1]['at']))):
                raise ValueError
    cur = next(iter(w['recent']), None)
    if cur and cur['slot'] == w['slot'] and cur['source'] != 'slinky':
        if (not anchor or cur['first'] < anchor or cur['source'] != w['reason'] or not q['at'] or cur['at'] < q['at']
                or q['verdict'] not in (('missing',) if cur['source']=='rescue' else ('blocked','unaligned','expired','reused'))
                or set(q['venues']) != venues or q['venues']['Bitstamp']['funding'] != 'enabled'
                or any(v['market'] != 'operational' or v['mode'] or v['funding'] == 'restricted'
                       or set(v['flags']) - {'unmatched'} for v in q['venues'].values())):
            raise ValueError
    elif w['reason'] in ('rescue', 'reuse'):
        raise ValueError


def direct_stage(s):
    w = s.get('tao')
    if not w or w['anchor'] is None or not w['recent'] or w['recent'][0]['slot'] != w['slot']:
        return None
    rows = w['recent']
    if all(r['source'] == 'slinky' for r in rows):
        return None
    current = rows[0]
    if current['first'] < w['anchor']:
        return 'waiting'
    if current['bps'] >= 10:
        return 'wide'
    if len(rows) == 2 and w['confirmed'] is not None:
        prev = rows[1]
        if (prev['first'] >= w['anchor'] and prev['bps'] < 10 and prev['last'] < current['first']
                and current['slot'] == prev['slot']+1 and 0 < current['at']-prev['at'] <= 390):
            return 'confirmed'
    return 'first'


def coverage(s, slots, now):
    w = s['tao']
    def rate(n):
        if not 0 <= n <= slots <= 2016:
            raise ValueError
        return f"{n:d}/{slots:d} ({100*n/slots:.1f}%)" if slots else 'sans cycle'
    lines = [f"  Couverture TAO · bruts Slinky {rate(s['count'])} · vérifiés Slinky {rate(s['verified_count'])}"
             f" · avec contrôles directs {rate(s['verified_count']+w['added'])}"]
    for venue in ('Coinbase', 'Bitstamp'):
        x = w['seen'][venue]
        seen = utc(x['at']) if x['at'] else 'absent du cycle' if w['reason'] != 'unchecked' else 'sans diagnostic'
        lines.append(f"  Flux Slinky · {venue} · {seen} · {x['count']:d}/{w['tracked']:d} cycles suivis")
    lines.append(f"  Contrôle TAO · {TAO[w['reason']]} · {w['calls']:d}/8 requêtes sur 60 min · {w['added']:d} paires supplémentaires")
    if w['recent']:
        row = w['recent'][0]
        lines.append(f"  Dernière paire hors restriction · {TAO[row['source']]} · {row['bps']:.5f} pb"
                     f" · {utc(row['at'])} · âge au bilan {duration(now-row['at'])}")
    if w['confirmed']:
        lines.append(f"  Retour TAO confirmé le {utc(w['confirmed'])} · secours arrêté pour cet incident")
    if w['added']:
        lines.append('  Les délais de convergence Slinky excluent les contrôles directs.')
    for row in w['history'][:3]:
        lines.append(f"  Hors série Slinky · {TAO[row['source']]} · {utc(row['at'])} · {row['bps']:.5f} pb"
                     f" · {LABELS[row['low']]} → {LABELS[row['high']]} · décalage {row['last']-row['first']:d} s")
    return lines


def recovery(s):
    """Snapshot only. Require new ordinary executions after the observed disruption."""
    clocks = s['fragmentation']['clocks']
    observed = [x for group in clocks.values() for x in group if x['basis'] == 'observed']
    if not observed and not s['reopenings']:
        return None
    q = s['quality']
    flags = {k for v in q['venues'].values() for k in v['flags']}
    pending = {key for key, group in clocks.items()
               if any(x['status'] in ('pending', 'censored') for x in group)}
    if 'trading' in pending or flags & {'halted', 'restricted'}:
        return 'trading'
    if 'transfers' in pending or flags & {'transfers', 'deposit', 'withdrawal'}:
        return 'transfers'
    if not q['at'] or flags & {'unknown', 'incident'}:
        return 'unknown'
    if 'monitoring' in flags:
        return 'watch'
    if s['key'] == 'bittensor' and not flags - {'unmatched'}:
        state = direct_stage(s)
        if state:
            return state
    if q['verdict'] != 'verified':
        return 'missing'
    # A price-only convergence during a wallet lock is never an all-clear.
    since = max([x['start'] if x['venue'] == 'pair' else x['end'] for x in observed]
                + [x['detected'] for x in s['reopenings']] + [0])
    rows = s['verified'][:2]
    current = rows[0]
    if (flags or set(q['venues']) != {'Coinbase', 'Bitstamp'} or current['at'] != q['at']
            or any(v['market'] != 'operational' or v['mode'] or v['evidence'] != 'matched'
                   for v in q['venues'].values())):
        return 'unknown'
    for row in rows:
        if (not 0 <= row['bps'] <= 10000 or not row['at']-300 <= row['first'] <= row['last'] <= row['at']
                or row['last']-row['first'] > 60):
            return 'unknown'
    if current['first'] < since:
        return 'waiting'
    if current['bps'] >= 10:
        return 'wide'
    if ('convergence' in pending or any(x['status'] in ('pending', 'censored') for x in s['reopenings'])
            or len(rows) < 2):
        return 'first'
    prev = rows[1]
    return ('confirmed' if len(s['history']) >= 2 and all(
                item['verdict'] == 'verified' and item['slot'] == row['slot'] and item['bps'] == row['bps']
                for item, row in zip(s['history'], rows))
            and prev['first'] >= since and prev['bps'] < 10
            and prev['last'] < current['first'] and current['slot'] == prev['slot']+1
            and 0 < current['at']-prev['at'] <= 390 else 'first')


def utc(value):
    return dt.datetime.fromtimestamp(value, dt.timezone.utc).strftime('%d/%m %H:%M:%S UTC')


def duration(seconds):
    if type(seconds) is not int or seconds < 0:
        raise ValueError
    return f"{seconds//3600} h {seconds//60%60:02d} min {seconds%60:02d} s"


def percent(bps):
    if type(bps) not in (int, float) or not 10 <= bps <= 10000:
        raise ValueError
    return f"{bps/100:.7f}".rstrip('0').rstrip('.')+'%'


def fragmentation(f):
    lines = []
    m = f['summary']
    if m:
        high = m['high']
        lines.append(f"  Orbit Fragmentation · dernière prime {LABELS[high]} sur {LABELS[m['low']]} "
                     f"+{percent(m['bps'])} · {utc(m['at'])}")
        lines.append(f"  Sous restriction ≥ 10 pb · max {percent(m['maximum'])} · médiane {percent(m['median'])}"
                     f" · {LABELS[high]} au-dessus {m['high_counts'][high]:d}/{f['count']:d}")
    for key, title in (('trading', 'Cotation'), ('convergence', 'Convergence'), ('transfers', 'Transferts')):
        shown = set()
        for row in f['clocks'][key]:
            venue = row['venue']
            if venue in shown:
                continue
            shown.add(venue)
            basis = {'observed': 'observé', 'announced': 'annoncé'}[row['basis']]
            result = (duration(row['seconds'])+' · '+utc(row['end']) if row['status'] == 'measured'
                      else LABELS[row['status']])
            lines.append(f"  {title} · {LABELS[venue]} · {basis} · {utc(row['start'])} → {result}")
        if not shown and (m or any(f['clocks'].values())):
            lines.append(f"  {title} · durée non mesurée")
    if f['timeline']:
        lines.append('  Chronologie UTC · 6 derniers événements au maximum')
        for event in f['timeline'][:6]:
            head = f"  {utc(event['at'])} · {LABELS[event['kind']]} · {LABELS[event['venue']]}"
            if 'high' in event:
                head += f" · {LABELS[event['high']]} +{percent(event['bps'])}"
            lines.append(head)
            outcomes = []
            for h in ('1', '6', '24'):
                x = event[h]
                if x['status'] == 'measured':
                    result = f"{x['usd']:+.3f}% USD"
                    if x['vs_btc'] is not None:
                        result += f" {x['vs_btc']:+.3f}% vs BTC"
                    if x['p90'] is None:
                        result += f" (réf. {x['n']:d}/24)"
                    else:
                        tag = 'inhabituel' if abs(x['usd']) > x['p90'] else 'dans la plage'
                        result += f" ({tag}, P90 {x['p90']:.3f}%, n={x['n']:d})"
                else:
                    result = LABELS[x['status']]
                outcomes.append('+'+h+' h '+result)
            lines.append('    '+' | '.join(outcomes))
        lines.append('  Mouvements inhabituels / comparables · variation absolue USD > P90 antérieur')
        for kind, group in f['impact'].items():
            counts = []
            for h in ('1', '6', '24'):
                x = group[h]
                rate = f"{x['unusual']:d}/{x['ranked']:d}" if x['ranked'] else 'sans référence'
                counts.append(f"+{h} h {rate}")
            lines.append(f"  {LABELS[kind]} · "+' · '.join(counts))
    return lines


def summary(data):
    if data['version'] not in (5, 6) or len(data['series']) != 7:
        raise ValueError
    lines = [f"Orbit v{data['version']:d} · {utc(data['at'])} · {data['slots']:d} cycles"]
    for s in data['series']:
        if data['version'] == 6 and s['key'] == 'bittensor':
            validate_tao(s, data)
        elif 'tao' in s:
            raise ValueError
        q = s['quality']
        lines.append(f"{NAMES[s['key']]} | bruts {s['count']:d} | validés {s['verified_count']:d}/{s['checked']:d}"
                     f" | {LABELS[q['verdict']]} | écarts sous restriction {s['fragmentation']['count']:d}")
        state = recovery(s)
        if state:
            lines.append(f"  Suivi de l’incident · {RECOVERY[state]}")
            pair = next((x for x in s['history'] if x['verdict'] in ('verified', 'price_only', 'fragmented')), None)
            if pair:
                lines.append(f"  Dernière comparaison · {utc(pair['at'])} · {pair['bps']:.5f} pb · {LABELS[pair['verdict']]} · Slinky")
            else:
                lines.append('  Aucune comparaison confirmée dans les relevés récents')
        if data['version'] == 6 and s['key'] == 'bittensor':
            lines.extend(coverage(s, data['slots'], data['at']))
        for name, info in q['venues'].items():
            evidence = LABELS[info['evidence']]
            if info['last'] is not None:
                evidence += f" · âge au contrôle {q['at']-info['last']:d} s"
            tags = [info['market'], info['mode'], *info['flags']]
            lines.append('  '+' · '.join([LABELS[name], *(LABELS[k] for k in dict.fromkeys(tags) if k), 'Slinky', evidence]))
        lines.extend(fragmentation(s['fragmentation']))
        for r in s['rejections']:
            lines.append(f"  Exclusion · {LABELS[r['venue']]} · {LABELS[r['reason']]} ×{r['count']:d} · {utc(r['at'])}")
        for e in s['reopenings'][:2]:
            state = f"seuil atteint après {e['seconds']:d} s" if e['status'] == 'normalized' else LABELS[e['status']]
            lines.append(f"  Reprise confirmée · {LABELS[e['venue']]} · {utc(e['detected'])} · convergence après reprise · {state}")
    return '\n'.join(lines)


if __name__ == '__main__':
    try:
        raw = sys.stdin.buffer.read(300001)
        if len(raw) > 300000:
            raise ValueError
        print(summary(json.loads(raw)))
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError, OSError, AttributeError, IndexError):
        raise SystemExit('Rapport Slinky v5/v6 absent ou invalide.') from None
