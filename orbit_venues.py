"""Private USD execution checks. Only fixed public feeds, no credentials or provider text in output."""
import re
import time

from orbit_spreads import ASSETS, MAX_AGE, SKEW, observe
from orbit_slinky_stats import timestamp

PAGES = {'Coinbase': 'kr0djjh0jyy9', 'Bitstamp': '66b0fzxdzs22'}
HOSTS = {'Coinbase': 'api.exchange.coinbase.com', 'Bitstamp': 'www.bitstamp.net',
         'CoinbaseStatus': 'status.coinbase.com', 'BitstampStatus': 'status.bitstamp.net'}
# Only deliberate, whole asset references. In particular a generic "link" is not LINK.
NAMES = {cid: re.compile(r'\b(?:'+symbol+'|(?i:'+cid+r'))\b') for cid, symbol in ASSETS.items()}
HALT = re.compile(r'\b(disabled|paused|halted|suspended|unavailable|stopped|offline|delayed|degraded|disrupted)\b', re.I)
TRADING = re.compile(r'\b(trading|trades?|orders?|matching)\b', re.I)
TRANSFERS = re.compile(r'\b(sends?|receives?|deposits?|withdrawals?|transfers?)\b', re.I)


def notices(data, venue, now):
    """Treat even an unclassified applicable notice as a veto, never infer reopening from prose."""
    if (not isinstance(data, dict) or not isinstance(data.get('page'), dict)
            or data['page'].get('id') != PAGES[venue] or not isinstance(data.get('incidents'), list)
            or len(data['incidents']) > 50):
        return None
    result = {cid: [] for cid in ASSETS}
    for item in data['incidents']:
        try:
            ref, name, updates = item['id'], item['name'], item['incident_updates']
            start = timestamp(item['created_at'])
            if (not re.fullmatch('[a-z0-9]{12}', ref) or item['status'] not in
                    ('investigating', 'identified', 'monitoring') or not 0 < start <= now
                    or not isinstance(updates, list) or not updates or not isinstance(name, str)):
                return None
            body = updates[0]['body']
            components = ' '.join(c['name'] for c in item.get('components', []))
            if not isinstance(body, str) or len(name)+len(body)+len(components) > 16000:
                return None
        except (ValueError, KeyError, TypeError, IndexError, OverflowError):
            return None
        text = name+' '+body+' '+components
        scope = [cid for cid, pattern in NAMES.items() if pattern.search(text)]
        flags = set()
        for sentence in re.split(r'[.;\n]|,\s*|\b(?:but|while|however)\b', name+'. '+body, flags=re.I):
            if not HALT.search(sentence) or re.search(r'\b(?:unaffected|not|no longer|restored|resumed)\b', sentence, re.I):
                continue
            if TRADING.search(sentence):
                flags.add('halted')
            if TRANSFERS.search(sentence) and not re.search(r'\bfiat\b', sentence, re.I):
                flags.add('transfers')
        if not scope:
            # A global service outage must not slip through. Ignore unrelated named coin incidents.
            if re.search(r'\([A-Z0-9]{2,12}\)', name) or not (flags or TRADING.search(text)
                    or re.search(r'\b(?:outage|exchange|api|platform|service disruption)\b', text, re.I)):
                continue
            scope = list(ASSETS)
        for cid in scope:
            result[cid].append(dict(ref=ref, start=start, flags=sorted(flags or {'incident'})))
    return result


def unique(rows, key, value):
    if not isinstance(rows, list) or len(rows) > 4000:
        return {}
    matches = [r for r in rows if isinstance(r, dict) and r.get(key) == value]
    return matches[0] if len(matches) == 1 else {}


def controls(get):
    pages = {v: notices(get(v+'Status', '/api/v2/incidents/unresolved.json'), v, int(time.time()))
             for v in PAGES}
    products = get('Coinbase', '/products')
    markets = get('Bitstamp', '/api/v2/markets/')
    currencies = get('Bitstamp', '/api/v2/currencies/')
    result = {}
    for cid, symbol in ASSETS.items():
        a = unique(products, 'id', symbol+'-USD')
        b = unique(markets, 'market_symbol', symbol.lower()+'usd')
        wallet = unique(currencies, 'currency', symbol)
        sources = {}
        for v in PAGES:
            alerts = pages[v][cid] if pages[v] is not None else []
            flags = {flag for notice in alerts for flag in notice['flags']}
            if pages[v] is None:
                flags.add('unknown')
            if v == 'Coinbase':
                fields = ('trading_disabled', 'cancel_only', 'auction_mode', 'post_only', 'limit_only')
                if (a.get('base_currency') != symbol or a.get('quote_currency') != 'USD'
                        or not a.get('status') or not all(type(a.get(k)) is bool for k in fields)):
                    flags.add('unknown')
                elif a['status'] != 'online' or any(a[k] for k in fields):
                    flags.add('restricted')
            else:
                if (b.get('base_currency') != symbol or b.get('counter_currency') != 'USD'
                        or b.get('trading') not in ('Enabled', 'Disabled')):
                    flags.add('unknown')
                elif b['trading'] == 'Disabled':
                    flags.add('halted')
                for k in ('deposit', 'withdrawal'):
                    if wallet.get(k) == 'Disabled':
                        flags.add(k)
                    elif wallet.get(k) != 'Enabled':
                        flags.add('unknown')
            sources[v] = dict(flags=sorted(flags), notices=alerts, last=None, matched=None)
        result[cid] = sources
    return result


def tape(venue, rows, at):
    """Preserve the venue's execution time to whole seconds, as in the study."""
    if not isinstance(rows, list) or len(rows) > 2000:
        return None
    trades = []
    for row in rows:
        try:
            if venue == 'Coinbase':
                stamp = timestamp(row['time'])
                size = row['size']
            else:
                if not re.fullmatch(r'[0-9]{9,10}', row['date']):
                    return None
                stamp = int(row['date'])
                size = row['amount']
            if (not 0 < stamp <= at or not all(isinstance(s, str) and len(s) <= 48
                    and re.fullmatch(r'[0-9]+(?:\.[0-9]+)?', s) and 0 < float(s) < 1e15
                    for s in (size, row['price']))):
                return None
            trades.append((stamp, float(row['price'])))
        except (KeyError, TypeError, ValueError, OverflowError):
            return None
    return trades


def check(cid, sample, sources, get):
    symbol = ASSETS[cid]
    window = 'minute' if symbol in ('BTC', 'ETH', 'SOL') else 'hour'
    paths = {'Coinbase': '/products/'+symbol+'-USD/trades?limit=100',
             'Bitstamp': '/api/v2/transactions/'+symbol.lower()+'usd/?time='+window}
    observed = sample.get('observed', {}) if sample else {}
    for venue, info in sources.items():
        # Keep checking the last trade of a halted asset even if the raw feed went silent.
        if not sample and not any(x['flags'] for x in sources.values()):
            continue
        trades = tape(venue, get(venue, paths[venue]), int(time.time()))
        if trades is None:
            if 'unknown' not in info['flags']:
                info['flags'].append('unknown')
            continue
        last = max((t for t, _ in trades), default=None)
        info['last'] = last
        if not last or last < int(time.time())-MAX_AGE:
            reason = 'stale' if last or (venue == 'Bitstamp' and window == 'hour') else 'unknown'
            if reason not in info['flags']:
                info['flags'].append(reason)
        if venue in observed:
            price, seen = observed[venue]
            # Do not validate by merely finding the same price later in the tape.
            info['matched'] = max((t for t, p in trades if p == price and seen-SKEW <= t <= seen), default=None)
            if info['matched'] is None:
                info['flags'].append('unmatched')
    now = int(time.time())
    flags = {flag for x in sources.values() for flag in x['flags']}
    if flags:
        return 'blocked', None
    if not sample or set(observed) != set(PAGES):
        return 'missing', None
    rows = [('USD', v, observed[v][0], info['matched']) for v, info in sources.items()]
    feed = {}
    observe(feed, cid, rows, now, False)
    verified = next(iter(feed[cid]['samples']), None)
    if not verified or any(verified[k] != sample[k] for k in ('low', 'high', 'bps', 'quote')):
        return 'unaligned', None
    return 'verified', verified
