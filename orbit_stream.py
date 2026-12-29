#!/usr/bin/env python3
"""Continuous Jetstream reader. Retain hourly aggregates, never post bodies."""
import asyncio
from collections import Counter
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import socket
import ssl
import statistics
import sys
import time

if __name__ == '__main__' and sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import orbit_bluesky as pilot

HOUR = 3600
KEEP = 90 * 24
SERVERS = (pilot.STREAM, pilot.STREAM.replace('us-east.', 'us-west.'))
EXTRA = {
    'bullish': re.compile(r"\b(?:strong buy|uptrend|long on|tendance haussière|je suis long|je renforce)\b", re.I),
    'bearish': re.compile(r"\b(?:strong sell|downtrend|short on|tendance baissière|je suis short|je vends)\b", re.I),
    'neutral': re.compile(r"\b(?:rangebound|range[- ]bound|flat outlook|sans tendance|en range)\b", re.I),
}
DOUBT = re.compile(r"\b(?:could|would|might|but|mais|peut|pourrait|ni|aucun|plus du tout|fake|sarcasm)\b|n['’]|[🙃🤡]", re.I)


def classify(text):
    match = pilot.classify(text)
    if not isinstance(match, tuple):
        return match
    assets, _, normalized = match
    votes = [key for key, pattern in pilot.TONES.items()
             if pattern.search(normalized) or EXTRA[key].search(normalized)]
    uncertain = pilot.UNCERTAIN.search(normalized.replace('sans tendance', '')) or DOUBT.search(normalized)
    label = votes[0] if len(assets) == len(votes) == 1 and not uncertain else 'unknown'
    return assets, label, normalized


def hour(now):
    return int(now // HOUR) * HOUR


def window(start):
    return dict(start=start, salt=os.urandom(32).hex(), posts={}, received=0, active=0, overflow=0,
                rejected=0, filtered=0, failures={})


def ingest(state, message, now):
    """Use event UTC for assignment and contiguous live receipt time for coverage."""
    w = state['window']
    try:
        item = json.loads(message)['payload']
        seq, op, did, key = item['seq'], item['operation'], item['did'], item['rkey']
        stamp = pilot.timestamp(item['time'])
        if (item['$type'] != 'network.bsky.jetstream.subscribeEvents#commit'
                or item['collection'] != pilot.COLLECTION or type(seq) is not int or not 0 < seq < 10**15
                or op not in ('create', 'update', 'delete') or not isinstance(did, str)
                or not did.startswith('did:') or not 5 <= len(did) <= 2048 or '\0' in did
                or not isinstance(key, str) or not 1 <= len(key) <= 512 or '\0' in key
                or stamp is None or not -5 <= now - stamp <= 30 or hour(stamp) != w['start']):
            raise ValueError()
        if seq <= state['cursor']:
            return False
        record = (did + '\0' + key).encode()
        if op != 'delete':
            text = item['record']['text']
            if not isinstance(text, str) or len(text) > 3000:
                raise ValueError()
            text.encode()
    except (ValueError, KeyError, TypeError, RecursionError):
        w['rejected'] += 1
        return False

    state['cursor'] = seq
    if state['last']:
        w['active'] += max(0, min(5, now - state['last']))
    state.update(last=now, event=stamp)
    match = classify(text) if op != 'delete' else None
    if op == 'create':
        w['received'] += 1
        if not match:
            return True
    salt = bytes.fromhex(w['salt'])

    def digest(value):
        return hashlib.blake2b(value, key=salt, digest_size=16).hexdigest()

    posts, token = w['posts'], digest(record)
    if op != 'create' and not posts.pop(token, None):
        return True
    if match == 'filtered':
        w['filtered'] += 1
    elif match:
        if len(posts) >= pilot.MAX_MATCHES:
            w['overflow'] += 1
        else:
            assets, tone, normalized = match
            posts[token] = [digest(did.encode()), digest(normalized.encode()), assets, tone]
    return True


def close(w):
    # Reuse the pilot's single-author vote and duplicate/conflict exclusions.
    counts = pilot.summarize(dict(w, active_seconds=w['active'], cpu_seconds=0), False, [])
    groups = {symbol: Counter() for symbol in pilot.ASSETS}
    for _, fingerprint, symbols, _ in w['posts'].values():
        for symbol in symbols:
            groups[symbol][fingerprint] += 1
    covered = w['active'] >= .9 * HOUR and not w['overflow']
    assets = {}
    for symbol, row in counts['assets'].items():
        assets[symbol] = dict(authors=row['authors'], mentions=row['mentions'],
                              largest=row['largest_author_share'], repeats=row['mentions']-len(groups[symbol]),
                              classified=row['classified'], votes=row['tone_counts'])
    return dict(end=w['start']+HOUR, covered=covered, active=round(w['active'], 2), assets=assets,
                **{k: w[k] for k in ('received', 'filtered', 'rejected', 'failures', 'overflow')})


def handoff(history, now):
    """Only coarse features from qualified hours can cross the service boundary."""
    end = hour(now)
    recent = [row for row in history[-31:] if row['covered'] and end-30*HOUR <= row['end'] <= end]
    usable = bool(recent and recent[-1]['end'] == end)
    prior = recent[:-1] if usable else recent
    out = dict(version=1, updated=int(now), end=end, covered=usable, progress=min(24, len(prior)), assets={})
    if not usable or out['progress'] < 24:
        return out
    for symbol, (key, _) in pilot.ASSETS.items():
        row = recent[-1]['assets'][symbol]
        base = statistics.median(x['assets'][symbol]['authors'] for x in prior[-24:])
        n = row['authors']
        if base < 5 or n < 5:
            continue
        concentrated = row['largest'] >= .35 or row['repeats'] >= .5 * row['mentions']
        if concentrated and row['mentions'] < 15:
            continue
        out['assets'][key] = dict(authors=n, baseline=base, concentrated=concentrated,
                                  previous=prior[-1]['assets'][symbol]['authors'] if prior[-1]['end'] == end-HOUR else None)
    return out


class Stream:
    def __init__(self, directory, bridge, now):
        self.path = directory / 'checkpoint.json'
        self.archive = directory / 'hours.json'
        self.bridge = bridge
        self.history = json.loads(self.archive.read_text()) if self.archive.exists() else []
        self.state = (json.loads(self.path.read_text()) if self.path.exists() else
                      dict(window=window(hour(now)), host=0, cursor=0, last=None, event=None))
        self.state['last'] = None
        self.saved = 0
        self.published = False
        self.tick(now)

    def tick(self, now):
        start = self.state['window']['start']
        if now < start:
            raise RuntimeError('Clock regressed')
        if now >= start+HOUR:
            row = close(self.state['window'])
            self.history = [h for h in self.history if hour(now)-KEEP*HOUR < h['end'] < row['end']]
            if row['end'] > hour(now)-KEEP*HOUR:
                self.history.append(row)
            pilot.write_private(self.archive, self.history)
            self.state.update(window=window(hour(now)), last=None)
            self.save(now)

    def save(self, now):
        pilot.write_private(self.path, self.state)
        last = self.state['last']
        if last and 0 <= now-last <= 30:
            # Write a complete file before making it readable to the snapshot process.
            temporary = self.bridge.with_suffix('.next')
            pilot.write_private(temporary, handoff(self.history, now))
            temporary.chmod(0o644)
            os.replace(temporary, self.bridge)
        else:
            self.bridge.unlink(missing_ok=True)
        self.saved = now
        self.published = bool(last and 0 <= now-last <= 30)

    def failover(self, now, reason):
        self.tick(now)
        errors = self.state['window']['failures']
        key = ('east', 'west')[self.state['host']] + '.' + reason
        errors[key] = errors.get(key, 0) + 1
        # A seq number from one region is never used to resume another region.
        self.state.update(host=1-self.state['host'], cursor=0, last=None)
        self.save(now)


def notify(stream, ready=False):
    address = os.environ.get('NOTIFY_SOCKET')
    if not address:
        return
    if address.startswith('@'):
        address = '\0' + address[1:]
    state = stream.state
    host = ('east', 'west')[state['host']]
    status = (f"STATUS=Jetstream {host} hours={len(stream.history)} "
              f"failures={sum(state['window']['failures'].values())}")
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.sendto((('READY=1\n' if ready else '') + status).encode(), address)


class ProtocolError(Exception):
    pass


async def collect(stream):
    connect = pilot.connector()
    state = stream.state
    delay = 2
    while True:
        url = SERVERS[state['host']]
        if state['cursor'] and state['event'] and 0 <= time.time()-state['event'] < 25:
            url += f"&cursor={state['cursor']}"
        else:
            state['cursor'] = 0
        try:
            async with connect(url, subprotocols=['xrpc.v1.json'], compression=None, max_size=262144,
                               max_queue=16, ping_interval=20, ping_timeout=15, open_timeout=10,
                               close_timeout=2) as ws:
                if ws.subprotocol != 'xrpc.v1.json':
                    raise ProtocolError('protocol')
                connected = valid = time.time()
                verified = False
                while True:
                    message = await asyncio.wait_for(ws.recv(), timeout=20)
                    now = time.time()
                    stream.tick(now)
                    if ingest(state, message, now):
                        valid = now
                        if not verified or now-stream.saved >= 60 or not stream.published:
                            stream.save(now)
                            notify(stream, ready=not verified)
                            verified = True
                        if now-connected >= 60:
                            delay = 2
                    elif now-valid >= 20:
                        raise ProtocolError('stale')
        except asyncio.TimeoutError:
            reason = 'timeout'
        except ProtocolError as exc:
            reason = str(exc)
        except socket.gaierror:
            reason = 'dns'
        except ssl.SSLError:
            reason = 'tls'
        except OSError:
            reason = 'network'
        except Exception as exc:
            # Never log frames, handles, client responses or exception strings.
            status = getattr(exc, 'status_code', None)
            reason = ('rate_limit' if status == 429 else 'upstream' if type(status) is int
                      and 500 <= status < 600 else 'handshake' if type(status) is int else 'transport')
        stream.failover(time.time(), reason)
        await asyncio.sleep(delay)
        delay = min(60, delay*2)


if __name__ == '__main__':
    os.umask(0o077)
    logging.disable(logging.CRITICAL)
    try:
        asyncio.run(collect(Stream(Path('/var/lib/orbit-social'), Path('/run/orbit-social/hour.json'), time.time())))
    except Exception:
        raise SystemExit('Attention collector unavailable. Check client, state and clock.') from None
