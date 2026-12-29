#!/usr/bin/env python3
"""Read-only verification of repeated public collection, never provider calls."""
import argparse
import datetime as dt
import json
import time

from deploy_front import public
from validate_snapshot import is_crypto, market_max_age, demo_quotes_current, valid_indicators, valid_context, valid_spreads, VOTE_IDS


class CollectionError(ValueError):
    pass


def timestamp(value):
    if not isinstance(value, str):
        raise CollectionError('Missing collection timestamp')
    stamp = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    if stamp.tzinfo is None:
        raise CollectionError('Timestamp has no timezone')
    return stamp.timestamp()


def inspect(data, now):
    result = {}
    for key in ('coingecko_markets',):
        status = data.get('status', {}).get(key, {})
        if status.get('ok') is not True:
            raise CollectionError(f'{key}: collection unavailable')
        stamp = timestamp(status.get('fetched_at'))
        age = now - stamp
        maximum = market_max_age(status)
        if not -60 <= age <= maximum:
            raise CollectionError(f'{key}: collection age {age:.0f}s exceeds the release check')
        result[key] = stamp
    coins = data.get('coins', [])
    if not coins or any(not is_crypto(c) for c in coins):
        raise CollectionError('Expected exclusively crypto assets')
    if any('xstock' in key.lower() for key in data.get('status', {})):
        raise CollectionError('Retired source remains in public feed')
    market = data['status']['coingecko_markets']
    if market.get('policy') == 'demo-250-v1':
        if not demo_quotes_current(data, now):
            raise CollectionError('Insufficient current dated crypto prices')
        if not data.get('indicators') or not valid_indicators(data['indicators'], market):
            raise CollectionError('Missing or inconsistent indicators')
    return result, len(coins)


def spreads_summary(data, now):
    if not valid_spreads(data):
        raise CollectionError('Missing or invalid venue comparison feed')
    counts = {}
    for key, records in data['spreads'].items():
        count = 0
        for record in records.values():
            if not record['samples']:
                continue
            sample = record['samples'][-1]
            if sample['at'] != record['checked'] or sample['at'] > now:
                continue
            if (sample['at']//86400 == now//86400 if key == 'daily' else now-sample['from'] <= 600):
                count += 1
        counts[key] = count
    return (f"Spreads: CoinGecko daily {counts['daily']}/5, Connect {counts['connect']}/5 "
            "current comparisons.")


def context_summary(data, now):
    if not valid_context(data):
        raise CollectionError('Invalid daily context')
    status = data.get('status', {})
    index = data.get('fear_greed')
    covered = []
    observed = None
    if index and status.get('alternative_me', {}).get('ok'):
        stamp = timestamp(index['observed_at'])
        if stamp <= now and stamp // 86400 == now // 86400:
            observed = index['observed_at']
    votes = data.get('votes', {})
    if status.get('coingecko_votes', {}).get('ok'):
        covered = sorted(cid for cid in VOTE_IDS if votes.get(cid, {}).get('ok')
                         and -60 <= now - timestamp(votes[cid]['fetched_at']) <= 90000)
    state = 'OK' if observed and len(covered) == len(VOTE_IDS) else 'LIMITED'
    return (f"Daily context {state}: Alternative.me BTC {observed or 'unavailable'}, "
            f"CoinGecko votes {len(covered)}/5 ({', '.join(covered) or 'unavailable'}).")


def verify(timeout=900, interval=30, research=False, radar=False, observatory=False, social=False, bubbles=False):
    observatory = observatory or social or bubbles
    radar = radar or observatory
    research = research or radar
    deadline = time.monotonic() + timeout
    previous, advances = {}, {'coingecko_markets': 0}
    last = None
    while True:
        data = json.loads(public('/data.json')[0])
        current, total = inspect(data, time.time())
        if research:
            block = data.get('indicators') or {}
            report = block.get('research')
            if not report or not valid_indicators(block, data['status']['coingecko_markets']):
                raise CollectionError('Missing or invalid research data')
            if radar and not report.get('radar'):
                raise CollectionError('Missing radar data')
            if observatory and not report.get('observatory'):
                raise CollectionError('Missing observatory data')
            if last:
                if (report['sequence'] < last['sequence']
                        or (report['sequence'] == last['sequence']) != (report['hash'] == last['hash'])):
                    raise CollectionError('Inconsistent public research sequence')
                if previous != current and report['sequence'] > last['sequence']:
                    advances['research'] = advances.get('research', 0) + 1
                    if social and not report.get('social', {}).get('hour'):
                        raise CollectionError('Missing current Bluesky handoff')
            last = report
        for key, stamp in current.items():
            if key in previous:
                if stamp < previous[key]:
                    raise CollectionError(f'{key}: collection timestamp regressed')
                if stamp > previous[key]:
                    advances[key] += 1
        previous = current
        print(f'Collection updates: crypto={advances["coingecko_markets"]}; {total} crypto assets.', flush=True)
        if advances['coingecko_markets'] >= 2 and (not research or advances.get('research', 0) >= 2):
            if research:
                coverage = len((last['macro'] or {}).get('indices', {}))
                print(f"Research v1: two advances, {len(last['ranks'])} ranked, l0g {coverage}/5, SHA-256 {last['hash']}")
            if radar:
                data_radar = last['radar']
                count = sum(s['rank'] is not None for s in data_radar['sectors'])
                print(f"Radar v1: {count}/7 baskets ranked, {len(data_radar['hours'])} hourly replays, "
                      f"{len(data_radar['reports'])} closed reports.")
            if observatory:
                obs = last['observatory']
                print(f"Observatory v1: {len(obs['points'])} participation readings, "
                      f"{len(obs['memory'])} current asset contexts, {len(obs['reliability'])} signal groups.")
            if bubbles:
                frames = [h for h in last['radar']['hours'] if len(h.get('bubbles', [])) >= 2]
                if not frames:
                    raise CollectionError('Missing hourly bubble snapshots')
                print(f"Bubble replay: {len(frames)}/24 hours, latest observation {frames[0]['at']}.")
            if social:
                hour = last.get('social', {}).get('hour')
                print(f"Bluesky: {hour['progress']}/24 reference hours, covered={hour['covered']}, "
                      f"{len(hour['signals'])} qualified signals.")
            print('PASS: crypto collection renewed twice; crypto-only public feed confirmed.')
            return data
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise CollectionError('Required collection renewals were not observed within the observation window')
        time.sleep(min(interval, remaining))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bubbles', action='store_true', help='Require archived market observations for Bubbles')
    parser.add_argument('--social', action='store_true', help='Require current Bluesky handoff and Observatory')
    parser.add_argument('--observatory', action='store_true', help='Require Observatory, Radar and Research updates')
    parser.add_argument('--radar', action='store_true', help='Require the research ledger and radar on each collection')
    parser.add_argument('--research', action='store_true', help='Require two advances of the public research ledger')
    parser.add_argument('--spreads', action='store_true', help='Validate the venue feed and report current coverage')
    parser.add_argument('--sentiment', action='store_true', help='Report daily coverage independently from market health')
    args = parser.parse_args()
    try:
        snapshot = verify(research=args.research, radar=args.radar, observatory=args.observatory, social=args.social, bubbles=args.bubbles)
        if args.spreads:
            print(spreads_summary(snapshot, time.time()))
        if args.sentiment:
            print(context_summary(snapshot, time.time()))
    except Exception as error:
        # Only locally authored validation errors may be printed; HTTP exceptions
        # can carry URLs and untrusted upstream response details.
        message = str(error) if type(error) is CollectionError else type(error).__name__
        raise SystemExit('Collection verification failed: ' + message)
