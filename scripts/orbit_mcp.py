#!/usr/bin/env python3
"""Orbit Research read-only stdio MCP. Only the validated public snapshot is queried."""
import json
import re
import sys
import time

from deploy_front import public
from verify_collection import inspect, timestamp
from validate_snapshot import valid_indicators, COIN_ID_RE

MODERN, LEGACY = '2026-07-28', '2025-11-25'
PREFIX = 'io.modelcontextprotocol/'
SERVER = {'name': 'orbit-research', 'version': '1.0.0'}
SOURCE = 'https://orbit.l0g.fr/data.json'
INFO = {'source': SOURCE, 'method': 'https://orbit.l0g.fr/docs/en/#research',
        'attribution': 'Orbit by l0g Lab, market data by CoinGecko, macro indices by l0g.fr (CC BY 4.0)'}
HOURS = dict(type='integer', enum=[1, 24, 168, 720])
ID = dict(type='string', pattern=COIN_ID_RE.pattern, maxLength=80)
TOOLS = {
    'orbit_research': ('Current research context, coverage and first BTC-relative recoveries.', {}),
    'orbit_resilience': ('Current phase, rank and compounded 24h return vs BTC by CoinGecko ID.', {'asset': ID}),
    'orbit_signal_stats': ('Non-overlapping signal windows. Hours from detection. USD percentages, gap in points.', {'hours': HOURS}),
    'orbit_precedents': ('Rotation entries by phase and rank third plus matched asset windows when available.',
                          {'asset': ID, 'hours': HOURS}),
    'orbit_daily_digest': ('Closing SHA-256 for an archived UTC day in the latest 90 seals.',
                           {'day': dict(type='string', pattern=r'^\d{4}-\d{2}-\d{2}$')})
}


def tools():
    for name, (description, properties) in TOOLS.items():
        yield dict(name=name, description=description, annotations=dict(readOnlyHint=True),
                   inputSchema=dict(type='object', properties=properties, required=list(properties),
                                    additionalProperties=False))


def validate(name, args):
    return (isinstance(name, str) and name in TOOLS and isinstance(args, dict)
            and set(args) == set(TOOLS[name][1])
            and ('hours' not in args or (type(args['hours']) is int and args['hours'] in HOURS['enum']))
            and ('asset' not in args or (isinstance(args['asset'], str) and COIN_ID_RE.fullmatch(args['asset'])))
            and ('day' not in args or (isinstance(args['day'], str)
                 and re.fullmatch('[0-9]{4}-[0-9]{2}-[0-9]{2}', args['day']))))


class Research:
    cached = None
    checked = None

    def snapshot(self):
        now = time.time()
        if self.checked is None or not 0 <= now-self.checked < 30:
            self.checked, self.cached = now, None
            self.cached = json.loads(public('/data.json')[0])
        data = self.cached
        if not data:
            raise ValueError('Unavailable')
        inspect(data, time.time())
        indicators = data['indicators']
        bitcoin = next(c for c in data['coins'] if c['id'] == 'bitcoin')
        if (not valid_indicators(indicators, data['status']['coingecko_markets'])
                or timestamp(indicators['observed']) != timestamp(bitcoin['last_updated'])):
            raise ValueError('Invalid data')
        return indicators['research']

    def query(self, name, args):
        data = self.snapshot()
        out = dict(INFO, version=1, observed=data['observed'], hash=data['hash'])
        obs = data.get('observatory')
        if obs and name!='orbit_daily_digest':
            out['observatory'] = dict(version=obs['version'], since=obs['since'],
                                      method='https://orbit.l0g.fr/docs/en/#observatory')
        if name == 'orbit_research':
            out.update({k: data[k] for k in ('since', 'sequence', 'macro', 'recovery')})
            out['ranked'] = len(data['ranks'])
            if 'radar' in data:
                out['radar'] = {k: data['radar'][k] for k in ('market', 'sectors', 'wave', 'preview')}
            if obs:
                out['observatory'].update({k:obs[k] for k in ('points','sectors','fragility','study')})
        elif name == 'orbit_daily_digest':
            out['digest'] = next((s for s in data['seals'] if s['day'] == args['day']), None)
            report = next((r for r in data.get('radar', {}).get('reports', []) if r['day'] == args['day']), None)
            if report:
                out.update(report=report, url='https://orbit.l0g.fr/#report/'+report['day'])
        elif name == 'orbit_signal_stats':
            out['windows'] = [w for w in data['windows'] if w['hours'] == args['hours'] and w['scope'] == 'all']
            if obs:
                out['observatory']['reliability'] = [r for r in obs['reliability'] if r['hours']==args['hours']]
        else:
            rank = data['ranks'].get(args['asset'])
            if obs:
                out['observatory']['quality'] = obs['quality'].get(args['asset'])
            out.update(asset=args['asset'], rank=rank)
            if name == 'orbit_precedents':
                out['windows'] = []
                item = obs and obs['memory'].get(args['asset'])
                if item:
                    sample = item['samples'][HOURS['enum'].index(args['hours'])]
                    memory = dict(group=item['group'], hours=args['hours'], n=sample[0], missed=sample[1])
                    if len(sample)==6:
                        memory.update(zip(('q1','median','q3','worstDrawdown'),sample[2:]))
                    out['observatory']['memory'] = memory
                if rank and rank['total'] >= 10:
                    scope = 'top' if 3*rank['rank'] <= rank['total'] else (
                        'bottom' if 3*rank['rank'] > 2*rank['total'] else 'middle')
                    out['windows'] = [w for w in data['windows'] if w['hours'] == args['hours']
                                      and w['kind'] == rank['phase'] and w['scope'] == scope]
        return out

    def handle(self, request):
        rid = request.get('id') if isinstance(request, dict) else None
        if type(rid) not in (str,int):
            rid = None
        def error(code, message, **extra):
            return dict(jsonrpc='2.0', id=rid, error=dict(code=code, message=message, **extra))
        if (not isinstance(request, dict) or request.get('jsonrpc') != '2.0'
                or not isinstance(request.get('method'), str)):
            return error(-32600, 'Invalid request')
        if 'id' not in request:
            return None
        if rid is None:
            return error(-32600, 'Invalid id')
        method, params = request['method'], request.get('params', {})
        if not isinstance(params, dict) or not isinstance(params.get('_meta', {}), dict):
            return error(-32602, 'Invalid params')
        meta = params.get('_meta', {})
        version = meta.get(PREFIX+'protocolVersion')
        modern = version is not None or method == 'server/discover'
        if modern and (not isinstance(version, str) or not isinstance(meta.get(PREFIX+'clientCapabilities'), dict)):
            return error(-32602, 'Missing protocol metadata')
        if modern and version != MODERN:
            return error(-32022, 'Unsupported protocol version', data=dict(supported=[MODERN, LEGACY], requested=version))
        if method == 'server/discover':
            result = dict(supportedVersions=[MODERN,LEGACY], capabilities={'tools': {}},
                          cacheScope='public', ttlMs=300000)
        elif method == 'initialize' and not modern:
            result = dict(protocolVersion=LEGACY, capabilities={'tools': {}}, serverInfo=SERVER)
        elif method == 'ping':
            result = {}
        elif method == 'tools/list':
            result = dict(tools=list(tools()))
            if modern:
                result.update(cacheScope='public', ttlMs=300000)
        elif method == 'tools/call':
            name, args = params.get('name'), params.get('arguments', {})
            if not validate(name, args):
                return error(-32602, 'Unknown tool or invalid arguments')
            try:
                payload = self.query(name, args)
                body = json.dumps(payload, allow_nan=False, separators=(',', ':'))
                result = dict(content=[dict(type='text', text=body)], structuredContent=payload, isError=False)
            except Exception:
                result = dict(content=[dict(type='text', text='Orbit research unavailable or stale.')], isError=True)
        else:
            return error(-32601, 'Method not found')
        if modern:
            result.update(resultType='complete', _meta={PREFIX+'serverInfo': SERVER})
        return dict(jsonrpc='2.0', id=rid, result=result)


def main():
    server = Research()
    limit = 65536
    stream = sys.stdin.buffer
    while line := stream.readline(limit+1):
        try:
            if len(line) > limit:
                while line and not line.endswith(b'\n'):
                    line = stream.readline(limit+1)
                raise ValueError
            response = server.handle(json.loads(line.decode('utf-8')))
        except (ValueError, RecursionError, OverflowError):
            response = dict(jsonrpc='2.0', id=None, error=dict(code=-32700, message='Parse error'))
        if response is not None:
            print(json.dumps(response, allow_nan=False, separators=(',', ':')), flush=True)


if __name__ == '__main__':
    main()
