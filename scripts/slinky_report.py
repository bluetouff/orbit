#!/usr/bin/env python3
"""Read-only, bounded summary of a private Orbit v4 report supplied on stdin."""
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
    'pending': 'en attente', 'censored': 'hors fenêtre', 'interrupted': 'nouvelle suspension',
}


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
            lines.append(f"  {title} · sans mesure")
    return lines


def summary(data):
    if data['version'] != 4 or len(data['series']) != 7:
        raise ValueError
    lines = [f"Orbit v4 · {utc(data['at'])} · {data['slots']:d} cycles"]
    for s in data['series']:
        q = s['quality']
        lines.append(f"{NAMES[s['key']]} | bruts {s['count']:d} | validés {s['verified_count']:d}/{s['checked']:d}"
                     f" | {LABELS[q['verdict']]} | écarts sous restriction {s['fragmentation']['count']:d}")
        lines.extend(fragmentation(s['fragmentation']))
        for name, info in q['venues'].items():
            age = 'transaction non vérifiée' if info['last'] is None else f"{q['at']-info['last']:d} s"
            tags = [info['market'], info['mode'], *info['flags']]
            lines.append('  '+' · '.join([LABELS[name], *(LABELS[k] for k in dict.fromkeys(tags) if k), age]))
        for r in s['rejections']:
            lines.append(f"  Exclusion · {LABELS[r['venue']]} · {LABELS[r['reason']]} ×{r['count']:d} · {utc(r['at'])}")
        for e in s['reopenings'][:2]:
            state = f"seuil atteint après {e['seconds']:d} s" if e['status'] == 'normalized' else LABELS[e['status']]
            lines.append(f"  Reprise · {LABELS[e['venue']]} · {utc(e['detected'])} · {state}")
    return '\n'.join(lines)


if __name__ == '__main__':
    try:
        raw = sys.stdin.buffer.read(300001)
        if len(raw) > 300000:
            raise ValueError
        print(summary(json.loads(raw)))
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError, OSError):
        raise SystemExit('Rapport Slinky v4 absent ou invalide.') from None
