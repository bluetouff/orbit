"""Read-only integrity check and private analysis, run as python3 -m scripts.research_report."""
import argparse
from collections import Counter
import contextlib
import datetime as dt
import json
import os
from pathlib import Path
import sqlite3
import stat
from statistics import median
import zlib

from orbit_bluesky import ASSETS, DAYS
from orbit_health import timestamp
from orbit_radar import last_market
from orbit_research import DAY, GRACE, iso, verify

DATABASE = Path('/var/lib/orbit/.orbit-indicators/v1.sqlite3')
PILOT = Path('/var/lib/orbit-bluesky/report.json')
# Asset baskets are proxies, not text or intent labels. No RWA proxy in this pilot.
BASKETS = dict(ai=('TAO',), defi=('AAVE','UNI'), memes=('DOGE',), oracles=('LINK',),
               networks=('ETH','SOL','ADA','XRP'), bitcoin=('BTC',))


def frames(db, start, end):
    rows = db.execute('SELECT body FROM ledger WHERE at>=? AND at<? ORDER BY at,seq', (start, end))
    for (body,) in rows:
        yield json.loads(zlib.decompress(body))


def day_report(db, day):
    start = dt.datetime.fromisoformat(day).replace(tzinfo=dt.timezone.utc).timestamp()
    counts = Counter()
    signals = Counter()
    for frame in frames(db, start, start+DAY):
        counts[frame['type']] += 1
        signals.update(kind for _, kind in frame.get('events', []))
    row = db.execute('SELECT hash FROM seals WHERE day=?', (day,)).fetchone()
    return dict(day=day, frames=counts, signals=signals, sealed=bool(row), hash=row[0] if row else None)


def prices(db, at):
    for frame in frames(db, at, at+GRACE+1):
        if frame['type'] != 'market':
            continue
        if at <= frame['stamp'] <= min(frame['at'], at+GRACE):
            return {symbol: row[1] for symbol, (cid, _) in ASSETS.items()
                    if (row := frame['inputs'].get(cid)) and at <= timestamp(row[0]) <= min(frame['at'], at+GRACE)}
    return {}


def move(first, last, key):
    if key in first and key in last:
        result = 100*(last[key]/first[key]-1)
        if -100 < result <= 100000:
            return round(result, 5)


def narratives(db, report):
    days = report['days']
    if (report['publication'] is not False or not isinstance(days, list) or len(days) > DAYS
            or timestamp(report['ends_at'])-timestamp(report['started_at']) != DAYS*DAY):
        raise ValueError('Invalid pilot report')
    result = []
    end = timestamp(report['started_at'])
    for i, day in enumerate(days):
        if (day['complete'] is not True or timestamp(day['started_at']) != end
                or timestamp(day['ends_at']) != end+DAY):
            raise ValueError('Unexpected pilot window')
        end += DAY
        history = days[i-7:i] if i >= 7 else []
        ready = bool(history) and all(d['covered'] is True for d in [*history, day])
        row = dict(end=iso(end), covered=day['covered'] is True, baseline=ready, baskets={})
        result.append(row)
        if not row['covered']:
            continue
        prev, current, following = (prices(db, end+n*DAY) for n in (-1,0,1))
        for name, members in BASKETS.items():
            def mentions(d):
                return sum(d['assets'][s]['mentions'] for s in members)
            total = mentions(day)
            baseline = median(mentions(d) for d in history) if ready else None
            ratio = total/baseline if baseline else None
            prior = history[-1] if ready else None
            phase = 'unknown'
            if ratio is not None:
                phase = ('surge' if ratio >= 2 else 'cooling' if mentions(prior) >= 2*baseline
                         and total <= baseline else 'within-range')
            assets = {}
            for symbol in members:
                a = day['assets'][symbol]
                assets[symbol] = dict(authors=a['authors'], largest_share=a['largest_author_share'],
                                      balance=a['balance'] if a['eligible'] else None,
                                      during_usd_pct=move(prev,current,symbol),
                                      following_usd_pct=move(current,following,symbol))
            row['baskets'][name] = dict(mentions=total, ratio_7d=ratio, activity=phase, assets=assets)
    return dict(publication=False, completed=len(days), uncovered=['RWA'], days=result)


def pilot():
    fd = os.open(PILOT, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_size > 1_000_000:
            raise ValueError('Unsafe pilot report')
        return json.loads(stream.read(1_000_001))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--anchor', help='Require an externally recorded SHA-256 in the chain')
    parser.add_argument('--at', type=dt.datetime.fromisoformat, help='Last actual observation within 10 minutes before this timestamp with timezone')
    parser.add_argument('--day', type=dt.date.fromisoformat)
    parser.add_argument('--bluesky', action='store_true', help='Include the private pilot assessment')
    args = parser.parse_args()
    if DATABASE.resolve() != DATABASE or not DATABASE.is_file() or DATABASE.stat().st_mode & 0o077:
        raise ValueError('Private store unavailable')
    with contextlib.closing(sqlite3.connect(DATABASE.as_uri()+'?mode=ro', uri=True)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('BEGIN')
        length, head = verify(db, args.anchor)
        out = dict(verified=length, hash=head)
        if args.at is not None:
            if args.at.tzinfo is None:
                raise ValueError('Timezone required')
            when = args.at.timestamp()
            out['replay'] = last_market(db, when-GRACE, when, inclusive=True)
        if args.day:
            out['day'] = day_report(db, args.day.isoformat())
        if args.bluesky:
            out['private'] = narratives(db, pilot())
        print(json.dumps(out, indent=2, allow_nan=False))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        raise SystemExit('Private research check failed: ' + type(error).__name__)
