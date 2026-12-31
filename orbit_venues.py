"""Private USD execution checks. Only fixed public feeds, no credentials or provider text in output."""
import re
import time

from orbit_spreads import ASSETS, MAX_AGE, SKEW, observe
from orbit_slinky_stats import GAP_THRESHOLD, timestamp

PAGES = {'Coinbase': 'kr0djjh0jyy9', 'Bitstamp': '66b0fzxdzs22'}
HOSTS = {'Coinbase': 'api.exchange.coinbase.com', 'Bitstamp': 'www.bitstamp.net',
         'CoinbaseStatus': 'status.coinbase.com', 'BitstampStatus': 'status.bitstamp.net'}
# Only deliberate, whole asset references. In particular a generic "link" is not LINK.
NAMES = {cid: re.compile(r'\b(?:'+symbol+'|(?i:'+cid+r'))\b') for cid, symbol in ASSETS.items()}
HALT = re.compile(r'\b(disabled|paused|halted|suspended|unavailable|stopped|offline)\b', re.I)
DELAY = re.compile(r'\b(delays?|delayed|degraded|disrupted|restricted|limit.only)\b', re.I)
RESTORED = re.compile(r'\b(re[- ]?enabled|restored|resumed|reopened|back online|operational again)\b', re.I)
TRADING = re.compile(r'\b(trading|trades?|orders?|matching)\b', re.I)
TRANSFERS = re.compile(r'\b(sends?|receives?|deposits?|withdrawals?|transfers?)\b', re.I)
LIMITS = {'restricted', 'transfers', 'deposit', 'withdrawal'}
MODES = ('cancel_only', 'auction_mode', 'post_only', 'limit_only')


def notice_state(name, updates, start, now, windows=None):
    """Apply dated clauses per service. The title is only the initial condition."""
    if not 1 <= len(updates) <= 100:
        raise ValueError
    entries = []
    for update in updates:
        stamp = timestamp(update['created_at']) if len(updates) > 1 or 'created_at' in update else start
        body = update['body']
        if not start <= stamp <= now or not isinstance(body, str) or len(body) > 16000:
            raise ValueError
        entries.append((stamp, body))
    # Prefer an explicit restriction over a conflicting same-second reopening.
    state = {}
    if windows is None:
        windows = {}
    resumed = None
    for stamp, text in [(start-1, name), *sorted(entries)]:
        for clause in re.split(r'[.;\n,]|\b(?:but|while|however)\b', text, flags=re.I):
            negative = re.search(r'\b(?:not|never|no longer|will|expect(?:ed)?|planning|until)\b', clause, re.I)
            if negative:
                continue
            restored = RESTORED.search(clause)
            halted = HALT.search(clause)
            for service, pattern in (('trading', TRADING), ('transfers', TRANSFERS)):
                if not pattern.search(clause) or (service == 'transfers' and re.search(r'\bfiat\b', clause, re.I)):
                    continue
                if halted:
                    value = 'halted' if service == 'trading' else 'transfers'
                elif DELAY.search(clause):
                    value = 'restricted' if service == 'trading' else 'transfers'
                elif restored or re.search(r'\bunaffected\b', clause, re.I):
                    value = None
                else:
                    continue
                previous, prior = state.get(service, (None, None))
                if prior == stamp and previous and (not value or previous == 'halted'):
                    continue
                # An incident headline is a fallback. Only explicit, dated updates
                # establish the endpoints of an announced outage.
                if stamp >= start and value in ('halted', 'transfers'):
                    if service not in windows or windows[service][1] is not None:
                        windows[service] = [stamp, None]
                if service == 'transfers' and not value:
                    both = (re.search(r'\btransfers?\b', clause, re.I) or
                            (re.search(r'\b(?:receives?|deposits?)\b', clause, re.I) and
                             re.search(r'\b(?:sends?|withdrawals?)\b', clause, re.I)))
                    if not both:
                        continue
                if stamp >= start and restored and not value and service in windows:
                    interval = windows[service]
                    if stamp > interval[0] and interval[1] is None:
                        interval[1] = stamp
                if service == 'trading':
                    if value == 'halted':
                        resumed = None
                    elif restored and previous == 'halted' and stamp >= start:
                        resumed = stamp
                state[service] = value, stamp
    # An open, unclassified incident still vetoes ordinary signals.
    return sorted({v for v, _ in state.values() if v} or {'incident'}), resumed


def notices(data, venue, now):
    """Separate provider announcements from live instrument and execution checks."""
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
            components = ' '.join(c['name'] for c in item.get('components', []))
            if len(name)+len(components) > 16000:
                return None
            windows = {}
            flags, resumed = notice_state(name, updates, start, now, windows)
            if resumed and flags == ['incident'] and item['status'] == 'monitoring':
                flags = ['monitoring']
            text = ' '.join([name, components, *(u['body'] for u in updates)])
        except (ValueError, KeyError, TypeError, IndexError, OverflowError, AttributeError):
            return None
        scope = [cid for cid, pattern in NAMES.items() if pattern.search(text)]
        if not scope:
            # A global service outage must not slip through. Ignore unrelated named coin incidents.
            if re.search(r'\([A-Z0-9]{2,12}\)', name) or not (flags != ['incident'] or TRADING.search(text)
                    or re.search(r'\b(?:outage|exchange|api|platform|service disruption)\b', text, re.I)):
                continue
            scope = list(ASSETS)
        for cid in scope:
            result[cid].append(dict(ref=ref, start=start, flags=flags, resumed=resumed, windows=windows))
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
            mode = None
            funding = 'unknown'
            if pages[v] is None:
                flags.add('unknown')
            if v == 'Coinbase':
                if (a.get('base_currency') != symbol or a.get('quote_currency') != 'USD'
                        or a.get('status') not in ('online', 'offline', 'delisted')
                        or not all(type(a.get(k)) is bool for k in ('trading_disabled', *MODES))):
                    flags.add('unknown')
                elif a['status'] != 'online' or a['trading_disabled']:
                    flags.add('halted')
                else:
                    mode = next((k for k in MODES if a[k]), None)
                    if mode:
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
            if flags & {'deposit', 'withdrawal', 'transfers'}:
                funding = 'restricted'
            elif pages[v] is not None:
                if (v == 'Bitstamp' and 'incident' not in flags and
                        all(wallet.get(k) == 'Enabled' for k in ('deposit', 'withdrawal'))):
                    funding = 'enabled'
                if v == 'Coinbase' and any(i['windows'].get('transfers', [None, None])[1] for i in alerts):
                    funding = 'enabled'
            market = ('halted' if 'halted' in flags else 'unknown' if flags & {'unknown', 'incident'}
                      else 'restricted' if 'restricted' in flags else 'operational')
            sources[v] = dict(market=market, mode=mode, funding=funding, flags=sorted(flags), notices=alerts,
                              last=None, matched=None, evidence='not_checked')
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


def trade_window(cid):
    return 'minute' if ASSETS[cid] in ('BTC', 'ETH', 'SOL') else 'hour'


def trade_paths(cid):
    symbol = ASSETS[cid]
    return {'Coinbase': '/products/'+symbol+'-USD/trades?limit=100',
            'Bitstamp': '/api/v2/transactions/'+symbol.lower()+'usd/?time='+trade_window(cid)}


def check(cid, sample, sources, get, *, tapes=None):
    paths = trade_paths(cid)
    observed = sample.get('observed', {}) if sample else {}
    for venue, info in sources.items():
        # Keep checking the last trade of a halted asset even if the raw feed went silent.
        if not sample and not any(x['flags'] for x in sources.values()):
            continue
        payload = get(venue, paths[venue])
        trades = tape(venue, payload, int(time.time()))
        if tapes is not None:
            tapes[venue] = trades
        if trades is None:
            info['evidence'] = 'unavailable' if payload is None else 'invalid'
            if 'unknown' not in info['flags']:
                info['flags'].append('unknown')
            continue
        last = max((t for t, _ in trades), default=None)
        info['last'] = last
        info['evidence'] = 'latest' if last else 'empty'
        if not last or last < int(time.time())-MAX_AGE:
            reason = 'stale' if last or (venue == 'Bitstamp' and trade_window(cid) == 'hour') else 'unknown'
            if reason not in info['flags']:
                info['flags'].append(reason)
        if venue in observed:
            price, seen = observed[venue]
            # Do not validate by merely finding the same price later in the tape.
            times = [t for t, p in trades if p == price]
            info['matched'] = max((t for t in times if seen-SKEW <= t <= seen), default=None)
            if info['matched'] is None:
                info['flags'].append('unmatched')
                if trades:
                    info['evidence'] = ('no_price' if not times else 'later_only' if min(times) > seen
                                        else 'outside_window')
            else:
                info['evidence'] = 'matched'
    now = int(time.time())
    flags = {flag for x in sources.values() for flag in x['flags']}
    if (flags - LIMITS - {'monitoring'} or
            any(x.get('mode') in ('auction_mode', 'post_only', 'cancel_only') for x in sources.values())):
        return 'blocked', None
    if not sample or set(observed) != set(PAGES):
        return ('blocked' if flags else 'missing'), None
    rows = [('USD', v, observed[v][0], info['matched']) for v, info in sources.items()]
    feed = {}
    observe(feed, cid, rows, now, False)
    verified = next(iter(feed[cid]['samples']), None)
    if not verified or any(verified[k] != sample[k] for k in ('low', 'high', 'bps', 'quote')):
        return 'unaligned', None
    if flags:
        # Keep separately from the verified baseline, even if both trades match.
        if verified['bps'] >= GAP_THRESHOLD and flags & LIMITS:
            return 'fragmented', verified
        return 'price_only', verified
    return 'verified', verified
