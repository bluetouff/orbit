#!/usr/bin/env python3
"""Read-only, bounded summary of a private Orbit v3 report supplied on stdin."""
import datetime as dt
import json
import sys


NAMES = {'bitcoin': 'BTC', 'ethereum': 'ETH', 'solana': 'SOL', 'chainlink': 'LINK', 'bittensor': 'TAO',
         'dex:ethereum': 'ETH/USDC', 'dex:chainlink': 'LINK/USDC'}
LABELS = {
    'verified': 'vérifié', 'blocked': 'exclu', 'unverified': 'non contrôlé', 'missing': 'sans relevé',
    'unaligned': 'transactions décalées', 'reused': 'transaction réutilisée', 'expired': 'transaction expirée',
    'fragmented': 'écart sous restriction', 'Coinbase': 'Coinbase', 'Bitstamp': 'Bitstamp', 'pair': 'paire',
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


def summary(data):
    if data['version'] != 3 or len(data['series']) != 7:
        raise ValueError
    lines = [f"Orbit v3 · {utc(data['at'])} · {data['slots']:d} cycles"]
    for s in data['series']:
        q = s['quality']
        lines.append(f"{NAMES[s['key']]} | bruts {s['count']:d} | validés {s['verified_count']:d}/{s['checked']:d}"
                     f" | {LABELS[q['verdict']]} | écarts sous restriction {s['fragmentation']['count']:d}")
        for name, info in q['venues'].items():
            age = 'transaction non vérifiée' if info['last'] is None else f"{q['at']-info['last']:d} s"
            tags = [info['market'], info['mode'], *info['flags']]
            lines.append('  '+' · '.join([LABELS[name], *(LABELS[k] for k in dict.fromkeys(tags) if k), age]))
        for r in s['rejections']:
            lines.append(f"  Exclusion · {LABELS[r['venue']]} · {LABELS[r['reason']]} ×{r['count']:d} · {utc(r['at'])}")
        for e in s['reopenings'][:2]:
            state = f"normalisation en {e['seconds']:d} s" if e['status'] == 'normalized' else LABELS[e['status']]
            lines.append(f"  Reprise · {LABELS[e['venue']]} · {utc(e['detected'])} · {state}")
    return '\n'.join(lines)


if __name__ == '__main__':
    try:
        raw = sys.stdin.buffer.read(300001)
        if len(raw) > 300000:
            raise ValueError
        print(summary(json.loads(raw)))
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError, OSError):
        raise SystemExit('Rapport Slinky v3 absent ou invalide.') from None
