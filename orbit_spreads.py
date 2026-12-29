"""Small, independent venue comparisons. No requests, order books or credentials."""
import datetime as dt
import itertools
import math
import os
import re
import stat

ASSETS = {'bitcoin': 'BTC', 'ethereum': 'ETH', 'solana': 'SOL', 'chainlink': 'LINK', 'bittensor': 'TAO'}
QUOTES = {'USDT': 'tether', 'USDC': 'usd-coin', 'USD': None}
CG = {'binance': 'Binance', 'gdax': 'Coinbase', 'kraken': 'Kraken', 'okex': 'OKX',
      'bitstamp': 'Bitstamp', 'bybit_spot': 'Bybit', 'kucoin': 'KuCoin', 'gate': 'Gate',
      'uniswap_v3': 'Uniswap V3', 'raydium2': 'Raydium', 'osmosis': 'Osmosis'}
CONNECT = {'binance_api': 'Binance', 'binance_ws': 'Binance', 'coinbase_api': 'Coinbase',
           'coinbase_ws': 'Coinbase', 'kraken_api': 'Kraken', 'kraken_ws': 'Kraken',
           'bitstamp_api': 'Bitstamp', 'bitstamp_ws': 'Bitstamp', 'okx_ws': 'OKX',
           'bybit_ws': 'Bybit', 'kucoin_ws': 'KuCoin', 'gate_ws': 'Gate',
           'uniswapv3_api-ethereum': 'Uniswap V3', 'uniswapv3_api-base': 'Uniswap Base',
           'raydium_api': 'Raydium', 'osmosis_api': 'Osmosis'}
DEX = {'Uniswap V3', 'Uniswap Base', 'Raydium', 'Osmosis'}
FEEDS = {'daily': CG, 'connect': CONNECT}
DAY = 86400
LIMIT = 31
MAX_AGE = 300
SKEW = 60
METRICS = '/run/orbit-connect/metrics.prom'


def valid(data, now):
    if not isinstance(data, dict) or set(data) != set(FEEDS):
        return False
    for feed, venues in FEEDS.items():
        assets = data[feed]
        if not isinstance(assets, dict) or not assets.keys() <= ASSETS.keys():
            return False
        for record in assets.values():
            if not isinstance(record, dict) or set(record) != {'checked', 'samples'}:
                return False
            checked, samples = record['checked'], record['samples']
            if (type(checked) is not int or not 0 < checked <= now or
                    not isinstance(samples, list) or len(samples) > LIMIT):
                return False
            prior = end = 0
            for sample in samples:
                if not isinstance(sample, dict) or set(sample) != {'at', 'low', 'high', 'from', 'to', 'bps', 'quote'}:
                    return False
                at, first, last = sample['at'], sample['from'], sample['to']
                if (any(type(x) is not int for x in (at, first, last)) or not prior < at <= checked
                        or not at-MAX_AGE <= first <= last <= at or first <= end or last-first > SKEW
                        or (prior and (at//DAY == prior//DAY if feed == 'daily' else at-prior < 300))
                        or sample['low'] not in venues.values() or sample['high'] not in venues.values()
                        or sample['low'] == sample['high'] or not isinstance(sample['quote'], str)
                        or sample['quote'] not in QUOTES or type(sample['bps']) not in (int, float)
                        or not 0 <= sample['bps'] <= 10000):
                    return False
                prior, end = at, last
    return True


def init(previous, now):
    data = previous.get('spreads')
    if not valid(data, now):
        return {key: {} for key in FEEDS}
    return {key: {cid: {'checked': v['checked'], 'samples': list(v['samples'])}
                  for cid, v in data[key].items()} for key in FEEDS}


def observe(feed, cid, rows, now, daily):
    """Match like quotes. Prefer CEX/DEX pairs, then the widest observed gap."""
    now = int(now)
    old = feed.get(cid, {})
    if 'checked' in old and (old['checked']//DAY == now//DAY if daily else now-old['checked'] < 300):
        return
    history = [x for x in old.get('samples', []) if x['at'] > now-(31*DAY if daily else 3600*6)]
    feed[cid] = {'checked': now, 'samples': history}
    latest = {}
    for quote, venue, price, stamp in rows:
        key = quote, venue
        if (type(price) not in (int, float) or not 0 < price < 1e15 or type(stamp) is not int
                or not now-MAX_AGE <= stamp <= now):
            continue
        if key not in latest or stamp > latest[key][0]:
            latest[key] = (stamp, price)
        elif stamp == latest[key][0] and price != latest[key][1]:
            latest[key] = (stamp, None)  # conflicting pools or feeds
    candidates = []
    for (q, v), (other, w) in itertools.combinations(sorted(latest), 2):
        t, p = latest[q, v]
        s, r = latest[other, w]
        if q != other or not p or not r or abs(t-s) > SKEW:
            continue
        low, high = (v, w) if p <= r else (w, v)
        gap = (max(p, r)/min(p, r)-1)*10000
        if not math.isfinite(gap) or gap > 10000:
            continue
        score = ((v in DEX) != (w in DEX), gap)
        candidates.append((score, {'at': now, 'low': low, 'high': high, 'quote': q,
                                   'from': min(t, s), 'to': max(t, s), 'bps': round(gap, 4)}))
    if candidates:
        sample = max(candidates, key=lambda x: x[0])[1]
        if not history or sample['from'] > history[-1]['to']:
            history.append(sample)
            del history[:-LIMIT]


def tickers(cid, payload):
    if cid not in ASSETS or not isinstance(payload, dict) or payload.get('id') != cid or not isinstance(payload.get('tickers'), list):
        return
    for row in payload['tickers'][:100]:
        if (not isinstance(row, dict) or row.get('coin_id') != cid or row.get('is_anomaly') is not False
                or row.get('is_stale') is not False or not isinstance(row.get('market'), dict)):
            continue
        key = row['market'].get('identifier')
        if not isinstance(key, str) or key not in CG:
            continue
        base, quote = row.get('base'), row.get('target')
        if not isinstance(base, str) or not isinstance(quote, str):
            continue
        if CG[key] in DEX:
            # DEX pairs may be addresses. Require both resolved asset IDs.
            quote = next((q for q, cid2 in QUOTES.items() if cid2 and cid2 == row.get('target_coin_id')), None)
        elif (base != ASSETS[cid] or quote not in QUOTES or row.get('target_coin_id') != QUOTES[quote]):
            continue
        if not quote:
            continue
        try:
            when = dt.datetime.fromisoformat(row['last_traded_at'].replace('Z', '+00:00'))
            if when.tzinfo:
                yield quote, CG[key], row.get('last'), int(when.timestamp())
        except (AttributeError, ValueError, KeyError, TypeError, OverflowError):
            continue


def metrics(text):
    """Only direct ticker matches. Never equate an off-chain ID with an unrelated index."""
    prices, stamps = {}, {}
    for line in text.splitlines():
        if not line.startswith(('side_car_provider_price{', 'side_car_provider_last_updated_id{')) or len(line) > 512:
            continue
        try:
            name, body = line.split('{', 1)
            raw, value = body.split('}', 1)
            if not re.fullmatch(r'[a-z_]+="[a-zA-Z0-9._/-]+"(?:,[a-z_]+="[a-zA-Z0-9._/-]+")*', raw):
                continue
            labels = dict(re.findall(r'([a-z_]+)="([^"]+)"', raw))
            if len(labels) != raw.count('='):
                continue
            provider, pair = labels['provider'], labels['id'].upper()
            if provider not in CONNECT:
                continue
            # Prices use the currency pair. Update times may use a venue's own ID.
            direct = re.fullmatch(r'(BTC|ETH|SOL|LINK|TAO)[_/-]?(USD|USDC|USDT)', pair)
            if not direct:
                continue
            pair = '/'.join(direct.groups())
            target = prices if name.endswith('_price') else stamps
            key = provider, pair
            target[key] = float(value) if key not in target else None
        except (KeyError, ValueError):
            continue
    for (provider, pair), price in prices.items():
        stamp = stamps.get((provider, pair))
        base, _, quote = pair.partition('/')
        if price is not None and stamp and stamp.is_integer() and quote in QUOTES:
            yield base, (quote, CONNECT[provider], price, int(stamp))


def collect_connect(data, now):
    # Optional bounded local Prometheus export, never a URL supplied by a user.
    if all(now-data.get(cid, {}).get('checked', 0) < 300 for cid in ASSETS):
        return
    rows = []
    try:
        fd = os.open(METRICS, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, 'rb') as f:
            info = os.fstat(fd)
            if stat.S_ISREG(info.st_mode) and info.st_size <= 2_000_000 and 0 <= now-info.st_mtime <= MAX_AGE:
                raw = f.read(2_000_001)
                if len(raw) <= 2_000_000:
                    rows = list(metrics(raw.decode('utf-8')))
    except FileNotFoundError:
        if not data:
            return
    except (OSError, UnicodeError):
        pass
    for cid, symbol in ASSETS.items():
        observe(data, cid, (row for base, row in rows if base == symbol), now, False)
