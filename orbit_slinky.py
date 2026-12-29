"""Private, bounded spread sampling. No export to the Orbit collector."""
import datetime as dt
import email.utils
import http.client
import json
import math
import os
from pathlib import Path
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import orbit_spreads as spreads
import orbit_slinky_stats as stats

STATE = Path('/var/lib/orbit-slinky')
RUNTIME = Path('/run/orbit-slinky')
SNAPSHOT = Path('/var/lib/orbit/orbit.json')
USDC = '0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48'
# Fixed Ethereum pools. Native ETH only, no wrapped proxies or USD conversion.
POOLS = {
    'ethereum': ('0x21c67e77068de97969ba93d4aab21826d33ca12bb9f565d8496e8fda8a82ca27',
                 '0x0000000000000000000000000000000000000000', 'Uniswap V4'),
    'chainlink': ('0xfad57d2039c21811c8f2b5d5b65308aa99d31559',
                  '0x514910771af9ca656af840dff83e8264ecf986ca', 'Uniswap V3'),
}
HOSTS = {'pools': 'api.geckoterminal.com', 'spot': 'data-api.binance.vision'}


def compare(cid, rows, at):
    feed = {}
    spreads.observe(feed, cid, rows, at, False)
    return next(iter(feed[cid]['samples']), None)


def cex(text, now):
    rows = list(spreads.metrics(text))
    results = {}
    for cid, symbol in spreads.ASSETS.items():
        valid = [item for base, item in rows if base == symbol and item[0] == 'USD'
                 and item[1] in ('Coinbase', 'Bitstamp')]
        sample = compare(cid, valid, now)
        if sample:
            results[cid] = sample
    return results


def markets():
    return {'markets': {base+'/USD': {
        'ticker': {'currency_pair': {'Base': base, 'Quote': 'USD'}, 'decimals': 5,
                   'min_provider_count': 2, 'enabled': True},
        'provider_configs': [{'name': 'coinbase_ws', 'off_chain_ticker': base+'-USD'},
                             {'name': 'bitstamp_ws', 'off_chain_ticker': base.lower()+'usd'}]
    } for base in spreads.ASSETS.values()}}


def reserve(sock):
    sock.bind(('127.0.0.1', 0))
    return sock.getsockname()[1]


def burst(executable, runtime, seconds=35):
    """Run the two WS subscriptions only while collecting a batch."""
    with tempfile.TemporaryDirectory(dir=runtime) as work, socket.socket() as guard:
        # Keep the optional market map client local with no blockchain connection.
        url = '127.0.0.1:'+str(reserve(guard))
        cfg = {'providers': {'marketmap_api': {'api': {'endpoints': [{'url': url}],
                                                       'interval': 3600000000000}}}}
        Path(work, 'config.json').write_text(json.dumps(cfg))
        Path(work, 'markets.json').write_text(json.dumps(markets()))
        with socket.socket() as grpc, socket.socket() as prom:
            port, metrics = reserve(grpc), reserve(prom)
        cmd = [str(executable), '--oracle-config', 'config.json', '--market-config-path', 'markets.json',
               '--host', '127.0.0.1', '--port', str(port), '--metrics-enabled',
               '--metrics-prometheus-address', '127.0.0.1:'+str(metrics), '--update-interval', '5000000000',
               '--log-std-out-level', 'error', '--log-file-level', 'error']
        results = {}
        with subprocess.Popen(cmd, cwd=work, env={'HOME': work, 'GOMAXPROCS': '1', 'GOMEMLIMIT': '96MiB'},
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as proc:
            try:
                end = time.monotonic()+seconds
                while time.monotonic() < end and proc.poll() is None:
                    time.sleep(2)
                    conn = http.client.HTTPConnection('127.0.0.1', metrics, timeout=2)
                    try:
                        conn.request('GET', '/metrics')
                        response = conn.getresponse()
                        raw = response.read(2_000_001)
                        if response.status == 200 and len(raw) <= 2_000_000 and proc.poll() is None:
                            results.update(cex(raw.decode(), int(time.time())))
                            if len(results) == len(spreads.ASSETS):
                                break
                    except (OSError, http.client.HTTPException, UnicodeError):
                        continue
                    finally:
                        conn.close()
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
        return results


def amount(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 48:
        raise ValueError
    n = float(value)
    if not 0 < n < 1e15:
        raise ValueError
    return n


def swap(payload, cid, now):
    """Use actual token amounts, never the API's derived USD valuation."""
    _, token, venue = POOLS[cid]
    rows = payload.get('data') if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return None
    for row in rows[:300]:
        try:
            a = row['attributes']
            if a.get('is_anomalous') is not False:
                continue
            stamp = stats.timestamp(a['block_timestamp'])
            if not now-300 <= stamp <= now:
                continue
            pair = a['from_token_address'].lower(), a['to_token_address'].lower()
            sent, received = amount(a['from_token_amount']), amount(a['to_token_amount'])
            if pair == (USDC, token) and a['kind'] == 'buy':
                quote, base = sent, received
            elif pair == (token, USDC) and a['kind'] == 'sell':
                quote, base = received, sent
            else:
                continue
            if quote >= 100:
                return ('USDC', venue, quote/base, stamp)
        except (AttributeError, TypeError, KeyError, ValueError, OverflowError):
            continue
    return None


def cross(cid, trade, payload, now):
    if not trade or not isinstance(payload, list):
        return None
    nearest = None
    distance = 60001
    for row in payload[:1000]:
        try:
            ms = row['time']
            if type(ms) is not int or not (now-300)*1000 <= ms <= now*1000:
                continue
            skew = abs(ms-trade[3]*1000)
            if skew < distance:
                nearest = ('USDC', 'Binance', amount(row['price']), ms//1000)
                distance = skew
        except (TypeError, KeyError, ValueError, OverflowError):
            continue
    return compare(cid, [trade, nearest], now) if nearest else None


def retry_at(status, header, now):
    delay = 900 if status in (418, 429) else 3600 if status in (401, 403, 451) else 300
    try:
        retry = now+int(header) if header.isdecimal() else email.utils.parsedate_to_datetime(header).timestamp()
        delay = max(delay, math.ceil(retry-now))
    except (ValueError, TypeError, OverflowError, AttributeError):
        pass
    return now+min(delay, stats.WEEK)


def fetch(db, source, path):
    conn = http.client.HTTPSConnection(HOSTS[source], timeout=6)
    status, header = 0, ''
    try:
        conn.request('GET', path, headers={'Accept': 'application/json', 'User-Agent': 'OrbitPrivateStudy/1'})
        response = conn.getresponse()
        status, header = response.status, response.getheader('Retry-After', '')
        if status == 200:
            raw = response.read(750001)
            if len(raw) <= 750000:
                return json.loads(raw)
    except (OSError, ValueError, RecursionError, http.client.HTTPException):
        pass
    finally:
        conn.close()
    with db:
        db.execute('INSERT OR REPLACE INTO cooldown VALUES (?,?,?)',
                   (source, retry_at(status, header, int(time.time())), status))
    return None


def dex(db, slot):
    now = int(time.time())
    if db.execute('SELECT 1 FROM cooldown WHERE until_at>?', (now,)).fetchone():
        return None
    cid = tuple(POOLS)[slot % len(POOLS)]
    path = '/api/v2/networks/eth/pools/'+POOLS[cid][0]+'/trades'
    trade = swap(fetch(db, 'pools', path), cid, int(time.time()))
    if trade:
        path = '/api/v3/trades?symbol='+spreads.ASSETS[cid]+'USDC&limit=1000'
        result = cross(cid, trade, fetch(db, 'spot', path), int(time.time()))
        if result:
            return cid, result
    return None


def context(path=SNAPSHOT):
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                return {}
            raw = f.read(6_000_001)
        if len(raw) <= 6_000_000:
            return stats.context(json.loads(raw), int(time.time()))
    except (OSError, ValueError, TypeError, AttributeError, KeyError, RecursionError, OverflowError):
        pass
    return {}


def notify(status, ready=False):
    address = os.environ.get('NOTIFY_SOCKET')
    if address:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
            sock.connect('\0'+address[1:] if address.startswith('@') else address)
            sock.sendall((('READY=1\n' if ready else '')+'STATUS='+status).encode())


class BudgetExpired(Exception):
    pass


def expire(*_):
    raise BudgetExpired


def status_line(report):
    seen = {row['key'] for row in report['series'] if row['count']}
    total = sum(row['count'] for row in report['series'])
    cex = len(seen & spreads.ASSETS.keys())
    deadline = dt.datetime.fromtimestamp(report['end'], dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    return (f"Private study slots={report['slots']} comparisons={total} "
            f"seen CEX/CEX={cex}/5 CEX/DEX={len(seen)-cex}/2 ends={deadline}")


def run():
    signal.signal(signal.SIGALRM, expire)
    db, start = stats.open_study(STATE/'study.sqlite', int(time.time()))
    end = start+stats.WEEK
    ready = False
    while True:
        now = int(time.time())
        slot = (now-start)//stats.STEP
        if now >= end:
            stats.publish(db, STATE, start, now)
            notify('Private study complete', True)
            return
        if slot < 0:
            raise ValueError('Clock before study')
        if end-now >= 10 and stats.reserve(db, slot):
            samples, quotes = {}, {}
            signal.alarm(min(65, end-now))
            try:
                samples = burst(Path(__file__).with_name('slinky'), RUNTIME)
                pair = dex(db, slot)
                quotes = context()
                if pair:
                    samples['dex:'+pair[0]] = pair[1]
            except BudgetExpired:
                pass
            finally:
                signal.alarm(0)
            at = int(time.time())
            if now <= at < end:
                stats.record(db, slot, samples, quotes, at)
        report = stats.publish(db, STATE, start, int(time.time()))
        notify(status_line(report), not ready)
        ready = True
        time.sleep(max(0, start+(slot+1)*stats.STEP-time.time()))


if __name__ == '__main__':
    os.umask(0o077)
    run()
