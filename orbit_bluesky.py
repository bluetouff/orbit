#!/usr/bin/env python3
"""Private 14-day coverage experiment. Never writes to Orbit's public feed."""
import asyncio
from collections import Counter, defaultdict
import datetime as dt
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import resource
import secrets
import socket
import statistics
import tempfile
import time

DAY, DAYS = 86400, 14
MAX_MATCHES = 20000
MIN_AUTHORS = 30
STREAM = ('wss://jetstream.us-east.bsky.network/xrpc/network.bsky.jetstream.subscribeEvents'
          '?collections=app.bsky.feed.post&kinds=commit')
COLLECTION = 'app.bsky.feed.post'
# Ambiguous tickers require a cashtag. Never resolve a free-form symbol to a quote.
ASSETS = {
    'BTC': ('bitcoin', r'\b(?:bitcoin|btc)\b'),
    'ETH': ('ethereum', r'\b(?:ethereum|eth)\b'),
    'SOL': ('solana', r'\bsolana\b|\$sol\b'),
    'LINK': ('chainlink', r'\bchainlink\b|\$link\b'),
    'TAO': ('bittensor', r'\bbittensor\b|\$tao\b'),
    'XRP': ('ripple', r'\bxrp\b'),
    'DOGE': ('dogecoin', r'\bdogecoin\b|\$doge\b'),
    'ADA': ('cardano', r'\bcardano\b|\$ada\b'),
    'AAVE': ('aave', r'\$aave\b'),
    'UNI': ('uniswap', r'\buniswap\b|\$uni\b'),
}
MATCH = re.compile('|'.join(f'(?P<{symbol}>{pattern})' for symbol, (_, pattern) in ASSETS.items()), re.I)
STRIP = re.compile(r'https?://\S+|@[\w.-]+', re.I)
PROMO = re.compile(r'\b(?:airdrop|giveaway|presale|referral|promo code|free tokens?|pr[ée]vente|parrainage)\b', re.I)
UNCERTAIN = re.compile(r'\?|\b(?:no|never|not|isn.t|won.t|don.t|pas|jamais|sans|if|si|maybe|peut-être)\b', re.I)
TONES = {
    'bullish': re.compile(r'\b(?:bullish|haussi(?:er|ère)s?|optimiste[s]?)\b', re.I),
    'bearish': re.compile(r'\b(?:bearish|baissi(?:er|ère)s?|pessimiste[s]?)\b', re.I),
    'neutral': re.compile(r'\b(?:neutral|neutres?|sideways)\b', re.I),
}


def classify(text):
    """High abstention by design. Unknown, mixed and neutral aren't interchangeable."""
    clean = STRIP.sub(' ', text)
    assets = sorted({m.lastgroup for m in MATCH.finditer(clean)})
    if not assets:
        return None
    if len(assets) > 3 or PROMO.search(clean):
        return 'filtered'
    hits = [label for label, pattern in TONES.items() if pattern.search(clean)]
    tone = hits[0] if len(assets) == len(hits) == 1 and not UNCERTAIN.search(clean) else 'unknown'
    return assets, tone, ' '.join(clean.casefold().split())


def utc(stamp):
    return dt.datetime.fromtimestamp(stamp, dt.timezone.utc).isoformat()


def timestamp(value):
    if not isinstance(value, str) or len(value) > 48:
        return None
    try:
        date = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
        return date.timestamp() if date.tzinfo else None
    except (ValueError, OverflowError, OSError):
        return None


def write_private(path, data):
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix='.checkpoint-')
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(data, stream, allow_nan=False, separators=(',', ':'))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def window():
    return dict(salt=secrets.token_hex(32), posts={}, received=0, filtered=0, rejected=0, overflow=0,
                active_seconds=0, messages=0, bytes=0, connections=0, errors=0, cpu_seconds=0, peak_rss=0)


def ingest(state, message, now):
    """Process a single v2 envelope. Only keyed digests and categories survive."""
    day = state['window']
    day['messages'] += 1
    day['bytes'] += len(message.encode()) if isinstance(message, str) else len(message)
    try:
        item = json.loads(message)['payload']
        seq, op, did, key = item['seq'], item['operation'], item['did'], item['rkey']
        stamp = timestamp(item['time'])
        if (item['$type'] != 'network.bsky.jetstream.subscribeEvents#commit' or item['collection'] != COLLECTION
                or type(seq) is not int or not 0 < seq < 10**15 or op not in ('create', 'update', 'delete')
                or not isinstance(did, str) or not did.startswith('did:') or len(did) > 2048
                or not isinstance(key, str) or not 1 <= len(key) <= 512 or stamp is None
                or not -60 <= now - stamp <= 180):
            raise ValueError()
        if seq <= state['cursor']:
            return False
        did.encode()
        key.encode()
        if op != 'delete':
            text = item['record']['text']
            if not isinstance(text, str) or len(text) > 3000:
                raise ValueError()
            text.encode()
    except (ValueError, TypeError, KeyError, RecursionError, UnicodeError):
        day['rejected'] += 1
        return False

    state['cursor'] = seq
    state['source_time'] = stamp
    previous = state['last']
    state['last'] = now
    day['active_seconds'] += max(0, min(5, now - previous)) if previous else 0
    salt = bytes.fromhex(day['salt'])
    def digest(value):
        return hashlib.blake2b(value.encode(), key=salt, digest_size=16).hexdigest()

    posts = day['posts']
    if op != 'create':
        # Revisions replace a matching observation in this 24 h window only.
        if not posts.pop(digest(did + '\0' + key), None) or op == 'delete':
            return True
    else:
        day['received'] += 1
    match = classify(text)
    if match == 'filtered':
        day['filtered'] += 1
    elif match:
        if len(posts) >= MAX_MATCHES:
            day['overflow'] += 1
        else:
            assets, tone, normalized = match
            posts[digest(did + '\0' + key)] = [digest(did), digest(normalized), assets, tone]
    return True


def summarize(day, finished, history):
    result = {k: v for k, v in day.items() if k not in ('posts', 'salt')}
    result.update(complete=finished, assets={}, matches=len(day['posts']))
    result['active_seconds'] = round(day['active_seconds'], 2)
    result['cpu_seconds'] = round(day['cpu_seconds'], 3)
    result['covered'] = finished and day['active_seconds'] >= DAY * .9 and not day['overflow']
    counts = defaultdict(Counter)
    labels = defaultdict(lambda: defaultdict(set))
    seen = set()
    for author, fingerprint, assets, tone in day['posts'].values():
        for symbol in assets:
            counts[symbol][author] += 1
            if fingerprint not in seen:
                labels[symbol][author].add(tone)
        seen.add(fingerprint)
    result['duplicates'] = result['matches'] - len(seen)
    total = sum(sum(c.values()) for c in counts.values())
    for symbol in ASSETS:
        mentions = sum(counts[symbol].values())
        # One voice per author. Abstain on conflicting views and prolific accounts.
        votes = Counter()
        for author, views in labels[symbol].items():
            known = views - {'unknown'}
            if len(known) == 1 and counts[symbol][author] <= 10:
                votes[next(iter(known))] += 1
        n = sum(votes.values())
        eligible = result['covered'] and n >= MIN_AUTHORS
        row = dict(mentions=mentions, authors=len(counts[symbol]), classified=n,
                   share=mentions/total if total else None,
                   largest_author_share=max(counts[symbol].values())/mentions if mentions else None,
                   tone_counts={key: votes[key] for key in TONES}, eligible=eligible,
                   balance=(votes['bullish']-votes['bearish'])/n if eligible else None,
                   relative_mentions=None)
        if result['covered'] and len(history) >= 7 and all(h['covered'] for h in history[-7:]):
            baseline = statistics.median(h['assets'][symbol]['mentions'] for h in history[-7:])
            if baseline:
                row['relative_mentions'] = mentions / baseline
        result['assets'][symbol] = row
    return result


class Pilot:
    def __init__(self, directory, now):
        self.path = directory / 'checkpoint.json'
        self.report = directory / 'report.json'
        if self.path.exists():
            self.state = json.loads(self.path.read_text())
        elif self.report.exists():
            raise ValueError('Missing checkpoint')
        else:
            self.state = dict(start=int(now), cursor=0, last=None, history=[], window=window())
        self.deadline = self.state['start'] + DAYS * DAY
        self.cpu = time.process_time()
        self.tick(now)
        self.save(now)

    def usage(self):
        day = self.state['window']
        cpu = time.process_time()
        day['cpu_seconds'] += cpu - self.cpu
        self.cpu = cpu
        day['peak_rss'] = max(day['peak_rss'], resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)

    def tick(self, now):
        state = self.state
        if now < state['start']:
            raise ValueError('Clock moved before start')
        history = state['history']
        while len(history) < DAYS and now >= state['start'] + (len(history)+1) * DAY:
            self.usage()
            start = state['start'] + len(history)*DAY
            history.append(dict(started_at=utc(start), ends_at=utc(start+DAY),
                                **summarize(state['window'], True, history)))
            state['window'] = window() if len(history) < DAYS else None
            self.save(now)
        return now < self.deadline

    def save(self, now):
        state = self.state
        history = state['history']
        current = None
        if state['window'] is not None:
            self.usage()
            current = summarize(state['window'], False, history)
        report = dict(started_at=utc(state['start']), ends_at=utc(self.deadline), updated_at=utc(now),
                      last_event_at=utc(state['source_time']) if state.get('source_time') else None,
                      finished=len(history) == DAYS,
                      days=history, current=current, publication=False,
                      eligible_days={sym: sum(d['assets'][sym]['eligible'] for d in history) for sym in ASSETS})
        write_private(self.path, state)
        write_private(self.report, report)
        self.saved = now


def notify(pilot, ready=False):
    """Report only locally generated counters and timestamps to systemd."""
    address = os.environ.get('NOTIFY_SOCKET')
    if not address:
        return
    if address.startswith('@'):
        address = '\0' + address[1:]
    state = pilot.state
    posts = sum(h['received'] for h in state['history']) + (state['window'] or {}).get('received', 0)
    status = (f"STATUS=Private pilot started {utc(state['start'])} ends {utc(pilot.deadline)} "
              f"posts={posts} days={len(state['history'])}/14")
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.sendto((('READY=1\n' if ready else '') + status).encode(), address)


def connector():
    # Debian bookworm (10.4) and trixie (15.0). Imported only by the pilot.
    from websockets.legacy.client import Connect
    class FixedEndpoint(Connect):
        def handle_redirect(self, uri):
            raise ValueError('Unexpected redirect')
    return FixedEndpoint


async def collect(pilot):
    connect = connector()
    state = pilot.state
    delay = 5
    while pilot.tick(time.time()):
        now = time.time()
        url = STREAM
        if state['cursor'] and state['last'] and 0 <= now-state['last'] < 120:
            url += f"&cursor={state['cursor']}"
        try:
            async with connect(url, subprotocols=['xrpc.v1.json'], compression=None, max_size=262144,
                               max_queue=16, ping_interval=20, ping_timeout=15, open_timeout=10,
                               close_timeout=2) as ws:
                if ws.subprotocol != 'xrpc.v1.json':
                    raise ValueError('Unexpected subprotocol')
                if not pilot.tick(time.time()):
                    return
                state['window']['connections'] += 1
                connected = time.time()
                verified = False
                while pilot.tick(time.time()):
                    message = await asyncio.wait_for(ws.recv(), timeout=30)
                    now = time.time()
                    if not pilot.tick(now):
                        return
                    accepted = ingest(state, message, now)
                    if accepted and not verified:
                        pilot.save(now)
                        notify(pilot, ready=True)
                        verified = True
                    if now-pilot.saved >= 60:
                        pilot.save(now)
                        notify(pilot)
                    if now-connected >= 60 and verified:
                        delay = 5
                    if now - max(connected, state['last'] or 0) > 60:
                        raise ValueError('No fresh events')
        except Exception:
            # Do not log messages, handles, host responses or network exceptions.
            now = time.time()
            if not pilot.tick(now):
                return
            state['window']['errors'] += 1
            pilot.save(now)
            await asyncio.sleep(min(delay, max(0, pilot.deadline-now)))
            delay = min(300, delay * 2)


async def main():
    pilot = Pilot(Path('/var/lib/orbit-bluesky'), time.time())
    if not pilot.tick(time.time()):
        notify(pilot, ready=True)
        return
    try:
        await asyncio.wait_for(collect(pilot), timeout=max(0, pilot.deadline-time.time()))
    except asyncio.TimeoutError:
        pass
    finally:
        if pilot.tick(time.time()):
            pilot.save(time.time())
        notify(pilot)


if __name__ == '__main__':
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        asyncio.run(main())
    except Exception:
        raise SystemExit('Private pilot unavailable. Check client, state and clock.') from None
