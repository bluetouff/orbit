"""Orbit Observatory v1. Dated, prospective studies inside the research transaction."""
import json
import math
from statistics import median, quantiles, correlation

from orbit_health import timestamp
from orbit_radar import BTC, MOVE, WEEK, HOUR, DAY, MAX_GAP, iso, unpack, market

HORIZONS = (1, 24, 168, 720)
PERIODS = ('price_change_percentage_1h_in_currency', MOVE, WEEK)
# Same partial reference as OrbitCore, checked for parity in the test suite.
EXCLUDED = frozenset("""
tether usd-coin usds ethena-usde dai usd1-wlfi
global-dollar paypal-usd ripple-usd falcon-finance united-stables usdd
bfusd usdgo gho open-usd usual-usd ylds
true-usd usdtb euro-coin first-digital-usd apxusd re-protocol-reusd
crvusd agora-dollar frax usx societe-generale-forge-eurcv figure-heloc
tether-gold hashnote-usyc ondo-us-dollar-yield blackrock-usd-institutional-digital-liquidity-fund pax-gold spiko-amundi-overnight-swap-fund-eur
blockchain-capital superstate-short-duration-us-government-securities-fund-ustb eutbl
""".split())
DIRECTION = dict(leading=1, recovering=1, lagging=-1, fading=-1,
                 crossing=1, confirmed=1, rolling=1, weakening=-1)


def quality(state, radar):
    result = {}
    for entry in (radar['wave'] or {}).get('hits', []):
        cid = entry['id']
        hit = state['watch']['hits'][cid]
        peak, change = hit['peak'], hit['change']
        kept = None if peak <= 0 or change is None else min(100, max(0, 100*(change/peak)))
        if hit['status'] != 'live':
            phase = 'interrupted' if hit['status']=='interrupted' else 'exited'
        elif change is not None and (change <= -.5+1e-10 or (peak >= .5-1e-10 and kept < 50-1e-10)):
            phase = 'weakening'
        elif change is not None and change >= .5-1e-10 and hit['last']-hit['start'] >= 900:
            phase = 'confirmed'
        else:
            phase = 'rolling' if hit['base'] else 'forming'
        result[cid] = dict(phase=phase, base=hit['base'], peak=peak, kept=kept)
    return result


def sectors(groups, ranked):
    result = {}
    for group in groups:
        if group['rank'] is None:
            continue
        moves = sorted(ranked[cid]['relative'] for cid in group['ids'])
        positives = sum(x for x in moves if x > 0)
        share = 100*(moves[-1]/positives) if positives else None
        without = median(moves[:-1])
        if group['now'] <= 0:
            tag = 'resilient' if group['rank']==1 or group['rank'] < group['prior'] else 'behind'
        elif group['ahead']*2 <= len(moves) or without <= 0:
            tag = 'narrow'
        else:
            tag = 'rotation' if group['rank'] < group['prior'] else 'broad'
        result[group['key']] = dict(tag=tag, top=share, without=without)
    return result


def participation(rows, field):
    benchmark = rows[BTC].get(field)
    if benchmark is None or benchmark <= -100:
        return {}
    return {k:c[field] > benchmark for k,c in rows.items()
            if k != BTC and c.get(field) is not None and c[field] >= -100}


def point(at, rows, mode):
    result = dict(at=iso(at), mode=mode, all=[], filtered=[])
    for field in PERIODS:
        universe = participation(rows,field)
        for group, values in [('all',list(universe.values())),
                              ('filtered',[v for k,v in universe.items() if k not in EXCLUDED])]:
            result[group].append([sum(values),len(values)] if len(values) >= 20 else None)
    return result


def archived_point(db, hour):
    for record in db.execute('SELECT * FROM ledger WHERE at>=? AND at<? ORDER BY at DESC,seq DESC',
                             (hour*HOUR, (hour+1)*HOUR)):
        frame = unpack(record)
        if frame['type'] != 'market':
            continue
        if 'observatory' in frame:
            return frame['observatory']['point']
        rows = {cid:dict(zip(frame['fields'], values)) for cid,values in frame['inputs'].items()
                if timestamp(values[0]) <= frame['at']}
        if BTC in rows:
            # Earlier descriptive observations do not enter any prospective study.
            return point(frame['at'],rows,(market(rows) or {}).get('mode'))


def history(db, at, current, previous):
    end = int(at//HOUR)
    known = {int(timestamp(x['at'])//HOUR):x for x in previous.get('points', [])[:-1]}
    series = []
    for h in range(end-24,end):
        item = known.get(h) or archived_point(db,h)
        if item:
            series.append(item)
    return [*series,current]


def correlation_shift(db, at):
    """Two separate seven-return blocks with identical, contiguous members."""
    daily = db.execute('SELECT day,stamp,body FROM daily ORDER BY day DESC LIMIT 14').fetchall()
    if (len(daily) < 14 or daily[0][0]-daily[-1][0]!=13 or daily[0][1] > at
            or at-daily[0][1] > DAY+MAX_GAP):
        return None
    samples = [json.loads(body) for _,_,body in reversed(daily)]
    series = {key:[s[key][0] for s in samples] for key in samples[0]
              if all(key in s and s[key][0] is not None for s in samples)}
    if BTC not in series:
        return None
    pairs = []
    for k, values in series.items():
        if k == BTC:
            continue
        blocks = [(values[i:i+7],series[BTC][i:i+7]) for i in (0,7)]
        if all(min(a)!=max(a) and min(b)!=max(b) for a,b in blocks):
            pairs.append([max(-1, min(1, correlation(a,b))) for a,b in blocks])
    if len(pairs) < 20:
        return None
    before, after = map(median,zip(*pairs))
    return dict(n=len(pairs),before=before,after=after,at=iso(daily[0][1]))


def fragility(db, state, at, rows, states, wave):
    # Compare identical members to the last valid observation at least 1h ago.
    now = participation(rows,MOVE)
    trail = state.setdefault('trail',[])
    trail[:] = [p for p in trail if 0 < at-p[0] <= HOUR+MAX_GAP]
    past = next((p for p in reversed(trail) if at-p[0] >= HOUR),None)
    trail.append([at,now])
    decline = None
    if past:
        common = set(now).intersection(past[1])
        if len(common)>=20:
            diff = 100*sum(now[k]-past[1][k] for k in common)/len(common)
            decline = dict(n=len(common),change=diff,at=iso(past[0]))
    gains = sorted((rows[k][MOVE] for k in now if rows[k][MOVE]>0),reverse=True)
    concentration = None
    if len(now)>=20 and len(gains)>=3:
        n = math.ceil(len(now)/10)
        concentration = dict(n=n,total=len(now),share=100*(sum(gains[:n])/sum(gains)))
    activity = [states[k]['pattern'] for k in now if 'pattern' in states.get(k,{})]
    stalled = dict(n=len(activity),busy=activity.count('busyFlat')) if len(activity)>=20 else None
    mature = [h for h in (wave or {}).get('hits',[]) if h['status']!='interrupted'
              and at-timestamp(h['start'])>=HOUR and
              (h['status']=='failed' or timestamp(h['last'])-timestamp(h['start'])>=HOUR)]
    failed = dict(n=len(mature),lost=sum(h['status']=='failed' for h in mature)) if mature else None
    corr = correlation_shift(db,at)
    flags = [concentration and concentration['share']>=60, decline and decline['change']<=-10,
             corr and corr['after']-corr['before']>=.15, stalled and stalled['busy']>=2,
             2*failed['lost']>=failed['n'] if failed and failed['n']>=3 else None]
    alert = flags.count(True)>=3 if flags.count(None)<=1 else None
    return dict(concentration=concentration,decline=decline,correlation=corr,stalled=stalled,
                failures=failed,flags=flags,alert=alert)


def fingerprints(rows, mode, macro):
    """Bucket membership uses only information available at the opening observation."""
    us = (macro or {}).get('indices',{}).get('us')
    btc = rows[BTC].get(MOVE)
    if not mode or not us or not us['nominal'] or btc is None or btc <= -100:
        return {}
    activity = {}
    for k,c in rows.items():
        if c['market_cap']>0 and c['total_volume']>=0:
            ratio = 1000*(c['total_volume']/c['market_cap'])
            if math.isfinite(ratio):
                activity[k] = math.log10(1+ratio)
    if len(activity)<20:
        return {}
    low,_,high = quantiles(activity.values(),method='inclusive')
    groups = {}
    for k,value in activity.items():
        if rows[k].get(MOVE) is None or rows[k][MOVE]<=-100:
            continue
        rel = 100*((100+rows[k][MOVE])/(100+rows[BTC][MOVE])-1)
        strength = 'ahead' if rel>.5+1e-10 else 'behind' if rel<-.5-1e-10 else 'flat'
        band = 'quiet' if value<low else 'busy' if value>high else 'usual'
        groups[k] = '/'.join((mode,strength,band,us['tone']))
    return groups


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS observation_results(
        study TEXT, identifier TEXT, context TEXT, hours INTEGER, start REAL,
        move REAL, btc REAL, peer REAL, loss REAL,
        PRIMARY KEY(study,identifier,context,hours,start))""")
    db.execute('''CREATE INDEX IF NOT EXISTS observation_all
                  ON observation_results(study,identifier,hours,start DESC)''')
    for action in ('UPDATE','DELETE'):
        db.execute(f"""CREATE TRIGGER IF NOT EXISTS guard_observation_{action}
                      BEFORE {action} ON observation_results
                      BEGIN SELECT RAISE(ABORT,'Immutable history'); END""")


def record(db, evidence, study, key, tag, hours, start, values):
    row = [study,key,tag,hours,start,*values]
    db.execute('INSERT INTO observation_results VALUES (?,?,?,?,?,?,?,?,?)',row)
    evidence['settled'].append(row)


def sample(db, study, key, tag, hours):
    return db.execute("""SELECT move,btc,peer,loss FROM observation_results
                      WHERE study=? AND identifier=? AND context=? AND hours=?
                      ORDER BY start DESC LIMIT 90""",(study,key,tag,hours)).fetchall()


def change(price, initial):
    value = 100*(price/initial-1)
    return value if math.isfinite(value) and -100 < value <= 100000 else None


def memory(db, state, evidence, at, rows, groups):
    """One running window per asset and horizon, even if its context changes."""
    pending = state.setdefault('examples',{})
    for hours in HORIZONS:
        active = pending.setdefault(str(hours),{})
        for k, item in list(active.items()):
            start, group, initial, peak, worst, last = item
            due = start+hours*HOUR
            c = rows.get(k)
            quote = timestamp(c['last_updated']) if c else None
            if c and at<=due+MAX_GAP and last<quote<=at:
                peak = max(peak,c['current_price'])
                worst = min(worst,100*(c['current_price']/peak-1))
                item[3:] = [peak,worst,quote]
            if at<due:
                continue
            usable = at<=due+MAX_GAP and c and due<=quote<=at
            if not usable and at<due+MAX_GAP:
                continue
            move = change(c['current_price'],initial) if usable else None
            record(db,evidence,'asset',k,group,hours,start,[move,None,None,worst if move is not None else None])
            del active[k]
        entries = [k for k in groups if k not in active]
        if entries:
            evidence['entries'][str(hours)] = entries
        for k in entries:
            price = rows[k]['current_price']
            active[k] = [at,groups[k],price,price,0,timestamp(rows[k]['last_updated'])]
    out = {}
    for k,group in groups.items():
        history = []
        for hours in HORIZONS:
            samples = sample(db,'asset',k,group,hours)
            measured = [(x[0],x[3]) for x in samples if x[0] is not None]
            n = len(measured)
            # [valid, missing, optional P25, median, P75, worst observed peak-to-trough]
            row = [n,len(samples)-n]
            if n>=10 and n*5>=4*len(samples):
                row.extend(quantiles([x[0] for x in measured],method='inclusive'))
                row.append(min(x[1] for x in measured))
            history.append(row)
        out[k] = dict(group=group, samples=history)
    return out


def stress_test(db, state, evidence, at, rows, alert):
    """Follow fixed cohorts of all aligned non-BTC assets regardless of later flags."""
    pending = state.setdefault('stress',{})
    out = []
    for h in (24,168):
        # An alert can begin while a quiet comparison window is still running.
        # Avoid overlapping starts within each condition and horizon.
        for tag in ('alert','other'):
            label = f'{tag}:{h}'
            item = pending.get(label)
            if item and at>=item['start']+h*HOUR:
                due = item['start']+h*HOUR
                quotes = [change(rows[k]['current_price'],v) for k,v in item['prices'].items()
                          if k in rows and due<=timestamp(rows[k]['last_updated'])<=at<=due+MAX_GAP]
                moves = [x for x in quotes if x is not None]
                valid = 5*len(moves)>=4*len(item['prices'])
                if valid or at>=due+MAX_GAP:
                    record(db,evidence,'stress','market',tag,h,item['start'],
                           [median(moves) if valid else None,None,None,None])
                    del pending[label]
            if label not in pending and alert is (tag=='alert') and len(rows)>=21:
                pending[label] = dict(start=at,prices={k:c['current_price'] for k,c in rows.items() if k!=BTC})
                evidence['stress'][label] = tag
            values = sample(db,'stress','market',tag,h)
            measured = [row[0] for row in values if row[0] is not None]
            n = len(measured)
            valid = n>=10 and 5*n>=4*len(values)
            out.append(dict(hours=h,tag=tag,n=n,missed=len(values)-n,
                            down=sum(x<0 for x in measured) if valid else None,
                            median=median(measured) if valid else None))
    return out


def record_signals(db, state, evidence, at, mode, closed, opened):
    """Bind the regime at entry. Ignore cohorts that started before this protocol."""
    origins = state.setdefault('origins',{})
    for label, item in closed.items():
        origin = origins.pop(label,None)
        if origin and origin[0]==item['start']:
            kind, h = label.split(':')
            record(db,evidence,'signal',kind,origin[1],int(h),origin[0],item['results']['all'])
    for label in opened:
        origins[label] = [at,mode or 'unknown']


def reversal_study(db, state, evidence, at, rows, quality_map, mode, wave, enter, resolve):
    """Freeze first detections per wave. Use the same peer rules as Research."""
    pending = state.setdefault('reversals',{})
    closed = set()
    for label,item in list(pending.items()):
        kind,h = label.split(':')
        result = resolve(item,rows,item['start']+int(h)*HOUR,at)
        if result is not None:
            record(db,evidence,'signal',kind,item['mode'],int(h),item['start'],result['all'])
            del pending[label]
            closed.add(label)
    if not wave:
        state.pop('seen',None)
        return
    if state.get('seen',{}).get('start')!=wave['start']:
        state['seen'] = dict(start=wave['start'],kinds={})
    # Never backdate a new method to a crossing reconstructed during migration.
    for kind in ('crossing','confirmed','rolling','weakening'):
        seen = state['seen']['kinds'].setdefault(kind,[])
        current = [hit['id'] for hit in wave['hits'] if hit['status']=='live' and
                   (kind=='crossing' or quality_map[hit['id']]['phase']==kind)]
        ids = sorted(k for k in current if k not in seen and k in rows)
        seen.extend(ids)
        if not ids or not mode or state['since']==iso(at):
            continue
        # Match only measurable members. Leave a missing family empty so
        # Research cannot select an unmeasurable control as a non-signal.
        eligible = {k for k,c in rows.items() if k!=BTC and
                    all(c.get(f) is not None and c[f]>-100 for f in (MOVE,WEEK))}
        if not eligible.issuperset(ids):
            continue
        peers = {k:({'reversal':kind if k in current else None} if k in eligible else {}) for k in rows}
        for h in HORIZONS:
            label = kind+':'+str(h)
            if label in pending or label in closed:
                continue
            cohort = enter(at,kind,ids,rows,peers,{},None)
            cohort['mode'] = mode
            pending[label] = cohort
            evidence['reversals'][label] = cohort['peers']


def score(kind, hours, regime, rows, due=None):
    """Newest first. Evaluate direction against BOTH controls, count ties as misses."""
    usable = [(x,b,p) for x,b,p,_ in rows if x is not None]
    n = len(usable)
    result = dict(kind=kind,hours=hours,regime=regime,n=n,missed=len(rows)-n,
                  nextDue=iso(due) if due is not None else None,stats=None)
    if n<10 or n*5<4*len(rows):
        return result
    direction = DIRECTION.get(kind)
    hit = [direction*(x-b)>0 and direction*(x-p)>0 for x,b,p in usable] if direction else []
    trend = None
    if direction and len(rows)>=20 and all(row[0] is not None for row in rows[:20]):
        trend = [sum(hit[10:20]),sum(hit[:10])]
    result['stats'] = dict(move=median(x for x,b,p in usable),btc=median(b for x,b,p in usable),
                           peer=median(p for x,b,p in usable),edge=median(x-p for x,b,p in usable),
                           beats=sum(x>b for x,b,p in usable),hits=sum(hit) if direction else None,trend=trend)
    return result


def reliability(db,state):
    keys = set(db.execute("SELECT DISTINCT identifier,hours,context FROM observation_results WHERE study='signal'"))
    deadlines = {}
    for source in ('origins','reversals'):
        for label,entry in state.get(source,{}).items():
            kind,h = label.split(':')
            start, regime = entry if source=='origins' else (entry['start'],entry['mode'])
            keys.add((kind,int(h),regime))
            for tag in (regime,'all'):
                deadlines[kind,int(h),tag] = start+int(h)*HOUR
    out = []
    for kind,h,tag in sorted(keys):
        out.append(score(kind,h,tag,sample(db,'signal',kind,tag,h),deadlines.get((kind,h,tag))))
    for kind,h in sorted({(k,h) for k,h,_ in keys}):
        rows = db.execute("""SELECT move,btc,peer,loss FROM observation_results
                           WHERE study='signal' AND identifier=? AND hours=?
                           ORDER BY start DESC LIMIT 90""",(kind,h)).fetchall()
        out.append(score(kind,h,'all',rows,deadlines.get((kind,h,'all'))))
    return out


def update(db, research, at, rows, states, ranked, radar, macro, closed, opened, enter, resolve):
    init(db)
    state = research.setdefault('observatory',dict(since=iso(at)))
    previous = research.get('report',{}).get('observatory',{})
    mode = (radar['market'] or {}).get('mode')
    current = point(at,rows,mode)
    ratings = quality(research,radar)
    baskets = sectors(radar['sectors'],ranked)
    flags = fragility(db,state,at,rows,states,radar['wave'])
    groups = fingerprints(rows,mode,macro)
    evidence = dict(version=1,point=current,quality=ratings,sectors=baskets,fragility=flags,
                    groups=groups,settled=[],entries={},stress={},reversals={})
    record_signals(db,state,evidence,at,mode,closed,opened)
    reversal_study(db,state,evidence,at,rows,ratings,mode,radar['wave'],enter,resolve)
    public = dict(version=1,since=state['since'],quality=ratings,sectors=baskets,
                  points=history(db,at,current,previous),fragility=flags,
                  memory=memory(db,state,evidence,at,rows,groups),
                  study=stress_test(db,state,evidence,at,rows,flags['alert']),
                  reliability=reliability(db,state))
    return public,evidence
