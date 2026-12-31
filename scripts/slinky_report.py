#!/usr/bin/env python3
"""Read-only, bounded summary of a private Orbit v5 report supplied on stdin."""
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
    if data['version'] != 5 or len(data['series']) != 7:
        raise ValueError
    lines = [f"Orbit v5 · {utc(data['at'])} · {data['slots']:d} cycles"]
    for s in data['series']:
        q = s['quality']
        lines.append(f"{NAMES[s['key']]} | bruts {s['count']:d} | validés {s['verified_count']:d}/{s['checked']:d}"
                     f" | {LABELS[q['verdict']]} | écarts sous restriction {s['fragmentation']['count']:d}")
        state = recovery(s)
        if state:
            lines.append(f"  Suivi de l’incident · {RECOVERY[state]}")
            pair = next((x for x in s['history'] if x['verdict'] in ('verified', 'price_only', 'fragmented')), None)
            if pair:
                lines.append(f"  Dernière comparaison · {utc(pair['at'])} · {pair['bps']:.5f} pb · {LABELS[pair['verdict']]}")
            else:
                lines.append('  Aucune comparaison confirmée dans les relevés récents')
        for name, info in q['venues'].items():
            evidence = LABELS[info['evidence']]
            if info['last'] is not None:
                evidence += f" · âge au contrôle {q['at']-info['last']:d} s"
            tags = [info['market'], info['mode'], *info['flags']]
            lines.append('  '+' · '.join([LABELS[name], *(LABELS[k] for k in dict.fromkeys(tags) if k), evidence]))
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
        raise SystemExit('Rapport Slinky v5 absent ou invalide.') from None
