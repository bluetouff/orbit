# Deploying Orbit2 on l0g.fr (snapshot architecture)

Orbit2 retains the existing `orbit` service names and filesystem paths.
Changing the repository or product name does not deploy anything by itself.

Same pattern as yct/us/euro/energy: a systemd timer regenerates a static JSON
snapshot outside the web root, Apache serves static files, the browser contacts
**no third party**, and **no secret** is exposed client-side. Logos are fetched
once server-side and served locally, so there is no browser request to the
CoinGecko CDN.

```text
  systemd timer (wake about every 30 s)
        |
        v
  build_snapshot.py --(HTTPS)--> CoinGecko markets, 60 s cache
        |                          + TTL-cached global/sentiment/macro/logos
        v
  /var/lib/orbit/orbit.json   (atomic write, outside web root)
  /var/lib/orbit/logos/*.png
        ^   ^
        |   | Alias /logos  (read-only, long cache)
        | Alias /data.json (read-only, 20 s cache + stale)
  Apache 443 --> /var/www/html/orbit/{index.html,app.css,i18n.js,core.js,insights.js,radar.js,observatory.js,bubbles.js,app.js,icons/}
```

Repository layout: `web/` (static front), `deploy/` (service, timer, vhost),
`build_snapshot.py` and `env.example` at the root.

---

## 0. Requirements

- DNS `A`/`AAAA`: `orbit.l0g.fr` -> zen IP.
- Apache modules: `sudo a2enmod ssl headers rewrite`
- Python 3. The builder only uses the standard library, no pip dependency.

---

## 1. System User And Directory Layout

```bash
sudo useradd --system --no-create-home --shell /usr/sbin/nologin orbit

sudo install -d -o orbit -g orbit -m 755 /var/lib/orbit /var/lib/orbit/logos
sudo install -d -m 755 /opt/orbit
sudo install -o root -g root -m 0755 build_snapshot.py /opt/orbit/
sudo install -o root -g root -m 0644 orbit_health.py /opt/orbit/
sudo install -o root -g root -m 0644 orbit_indicators.py /opt/orbit/
sudo install -o root -g root -m 0644 orbit_research.py /opt/orbit/
sudo install -o root -g root -m 0644 orbit_radar.py /opt/orbit/
sudo install -o root -g root -m 0644 orbit_observatory.py /opt/orbit/
sudo install -o root -g root -m 0644 orbit_spreads.py /opt/orbit/
sudo install -o root -g root -m 0755 scripts/validate_snapshot.py /opt/orbit/validate_snapshot.py

sudo install -d -m 755 /var/www/html/orbit
sudo install -o root -g root -m 0644 web/index.html /var/www/html/orbit/index.html
sudo install -o root -g root -m 0644 web/app.css    /var/www/html/orbit/app.css
sudo install -o root -g root -m 0644 web/core.js    /var/www/html/orbit/core.js
sudo install -o root -g root -m 0644 web/insights.js /var/www/html/orbit/insights.js
sudo install -o root -g root -m 0644 web/radar.js    /var/www/html/orbit/radar.js
sudo install -o root -g root -m 0644 web/observatory.js    /var/www/html/orbit/observatory.js
sudo install -o root -g root -m 0644 web/bubbles.js    /var/www/html/orbit/bubbles.js
sudo install -o root -g root -m 0644 web/i18n.js    /var/www/html/orbit/i18n.js
sudo install -o root -g root -m 0644 web/app.js     /var/www/html/orbit/app.js
sudo install -d -m 755 /var/www/html/orbit/icons
sudo install -o root -g root -m 0644 web/icons/*.svg web/icons/LICENSE /var/www/html/orbit/icons/
sudo install -o root -g root -m 0644 web/orbit.svg  /var/www/html/orbit/orbit.svg
sudo install -d -m 755 /var/www/html/orbit/legal
sudo install -o root -g root -m 0644 web/legal/index.html /var/www/html/orbit/legal/index.html
sudo install -d -m 755 /var/www/html/orbit/docs/en
sudo install -o root -g root -m 0644 web/docs/index.html /var/www/html/orbit/docs/index.html
sudo install -o root -g root -m 0644 web/docs/en/index.html /var/www/html/orbit/docs/en/index.html
# Do NOT copy local web/data.json to prod: use the server-generated snapshot.
```

---

## 2. Configuration (Server-Side Keys Only)

```bash
sudo install -d -o orbit -g orbit -m 750 /etc/orbit
sudo cp env.example /etc/orbit/orbit.env
sudo chown orbit:orbit /etc/orbit/orbit.env && sudo chmod 640 /etc/orbit/orbit.env
sudoedit /etc/orbit/orbit.env       # CG_API_TIER/CG_API_KEY, FRED_API_KEY
```

Choose the provider tier and supported profile before the first collection.
For a Demo key, create the profile before starting the service or timer:

```bash
printf 'demo-250-v1\n' | sudo tee /opt/orbit/collection.profile >/dev/null
sudo chown root:root /opt/orbit/collection.profile
sudo chmod 644 /opt/orbit/collection.profile
```

Unauthenticated CoinGecko availability is provider-dependent. Do not assume
that the legacy one-minute settings fit a Demo budget.
FRED supplies macro observations with publication dates. The daily context feeds
use no additional API key and do not enter the market signal calculations.

- [Alternative.me](https://alternative.me/crypto/fear-and-greed-index/) supplies a composite
  Bitcoin index. Orbit requests 31 observations once per UTC date, retries failed
  reads at most hourly and respects longer HTTP pauses. A missing date suppresses
  the corresponding point change. The daily value expires at the UTC date boundary.
  Keep the linked attribution adjacent to every display of this index.
- [CoinGecko votes](https://docs.coingecko.com/demo/reference/coins-id) are sampled by
  exact coin ID for bitcoin, ethereum, solana, chainlink and bittensor. Orbit attempts
  one ID per timer tick, once per UTC date after successful price and global collection.
  Accept the two percentages together only when they sum to 100 within rounding tolerance.
  The timestamp records retrieval. Vote counts are unavailable. Readings expire
  after 25 hours. A failed refresh withdraws the affected pair.
- Check `status.alternative_me`, `status.coingecko_votes`, `fear_greed` and `votes`.
  Five timer ticks may be needed after a cold start. A vote request receiving HTTP 429
  respects the shared CoinGecko pause and defers further votes until at least
  the next UTC day. The collector ignores retired provider settings. Deployment
  never edits the secret file.

---

## 3. First Manual Build

```bash
sudo install -o root -g root -m 0644 deploy/orbit-snapshot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start orbit-snapshot.service
ls -lh /var/lib/orbit/orbit.json /var/lib/orbit/logos | head
/usr/bin/python3 /opt/orbit/validate_snapshot.py /var/lib/orbit/orbit.json
```

---

## 4. systemd Timer

```bash
sudo cp deploy/orbit-snapshot.service deploy/orbit-snapshot.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now orbit-snapshot.timer
systemctl list-timers orbit-snapshot.timer
journalctl -u orbit-snapshot.service -n 20 --no-pager
```

---

## 5. Apache And Certificate

```bash
sudo cp deploy/orbit.l0g.fr.conf /etc/apache2/sites-available/orbit.l0g.fr.conf
sudo a2ensite orbit.l0g.fr
sudo apache2ctl configtest && sudo systemctl reload apache2
# certificate (webroot):
sudo certbot --apache -d orbit.l0g.fr      # or certonly --webroot -w /var/www/html/orbit
sudo systemctl reload apache2
```

---

## 6. Verify The Privacy Promise

On the deployed site, open the Network tab in devtools: **every** request must
target `orbit.l0g.fr` (HTML, `app.css`, `app.js`, `/data.json`, `/logos/*.png`).
There must be no request to `coingecko.com`, `coin-images.coingecko.com`,
`api.alternative.me`, `googleapis.com`, or any other third party. The CSP
`connect-src 'self'` enforces this anyway.

---

## 7. Capacity And API Limits

User traffic is decoupled from data providers:

- Browsers never contact CoinGecko, Alternative.me or FRED.
- 50,000 concurrent users read the same static `/data.json` and the same
  self-hosted `/logos/*.png`.
- Provider call volume depends only on the systemd timer, not on traffic.

Without a collection profile, the legacy settings (`ORBIT_TOP=500`, ~30 s timer) apply. Then one crypto-market
refresh calls CoinGecko for 2 `coins/markets` pages, cached for 60 s by default. CoinGecko `global` is fetched
at most every 120 s, and FRED at most every 3600 s. These two CoinGecko feeds alone
can require 108,000 calls per 30 days, plus up to five vote calls per UTC day. The Demo monthly allowance
cannot sustain that upper bound; do not enable a Demo key assuming minute limits
alone are sufficient. This is not a
guarantee against rate limits: check both minute limits and monthly credits on
the actual provider plan. Browser population does not change that number.
Missing logos are downloaded in bounded batches
(`ORBIT_LOGO_FETCH_PER_RUN`, default 60) to avoid a CDN spike at first start.

For 50,000 concurrent connections, the capacity point is therefore the static
serving layer, not provider API limits:

```bash
curl -I https://orbit.l0g.fr/data.json
curl -I https://orbit.l0g.fr/app.js
curl -I https://orbit.l0g.fr/legal/
curl -I https://orbit.l0g.fr/logos/bitcoin.png
```

Check: `Cache-Control` is present, gzip/deflate is active on JSON/JS/CSS, Apache
logs show no 5xx, and network throughput is sufficient. If traffic really
becomes massive, put Cloudflare/Fastly/nginx cache in front of Apache to absorb
`/data.json`, `app.js`, `app.css` and `/logos/*` without changing the builder.

---

## 8. Useful Settings

- **Provider cadence**: `OnUnitActiveSec` in the timer (default 30 s wakeup; per-feed caches determine provider calls). The front rereads the JSON roughly every 30 s, with jitter and a
  pause in hidden tabs
  (30-45 seconds in `app.js`).
- **Production Demo profile**: up to 250 assets / 300 s market cache / 3600 s global cache. The explicit profile overrides the legacy non-secret settings below.
- **Legacy crypto TTL**: `ORBIT_MARKETS_REFRESH_SEC` (default 60, bounded 60–180). A failed
  page retains the entire prior crypto universe and its original dates, while
  independent feeds continue. CoinGecko calls are spaced by two seconds.
- **Publication priority**: new complete crypto pages are published before optional
  feeds and logo downloads. Existing context keeps its original source dates until
  its own refresh completes; an interrupted enrichment stage cannot hide the new
  crypto prices. This adds no provider request and leaves the crypto TTL unchanged.
- **Slow-source TTLs**: `ORBIT_GLOBAL_REFRESH_SEC` (default 120),
  `ORBIT_MACRO_REFRESH_SEC`
  (default 3600). Non-due sources are reused from the previous snapshot.
- **Depth**: `ORBIT_TOP` (universe) and `ORBIT_SPARK_TOP` (coins with sparkline)
  in `orbit.env`. The larger it is, the heavier `orbit.json` gets.
- **Logo warmup**: `ORBIT_LOGO_FETCH_PER_RUN` caps new logo downloads per build.
  Logos already present do not trigger a provider call.
- **Watchlist / view**: 50 favorites maximum (`core.js`), 100 coins in the market
  view (`app.js`). Existing selections open the watchlist; new visitors see the
  bilingual home and an unselected real-data preview, then choose their coins.
  Favorites are persisted in the browser through `localStorage`
  (`orbit.favs.v1`): no account, no login, nothing is sent to the server.

## Upgrading an Existing Front

The installation sections above describe a new instance, not an unattended
upgrade. Before changing an existing production installation, inspect its real
vhost, aliases, service paths and timer. Back up the served front and record the
exact deployed revision. Do not change API cadence as part of a UI release.

This front requires `core.js` and `icons/` in addition to `app.js`, `app.css`,
`index.html`, `orbit.svg` and `legal/index.html`. Deploy these as one tested
release, not an `app.js`-only update. Use matching asset versions/cache busting
for activation so cached old scripts cannot run against the new HTML. Never
overwrite production `data.json`, logos or provider configuration with local
preview files. Keep rollback available and verify the served revision, CSP,
watchlist, source ages, asset dialog and legal scrolling before declaring success.

### Guarded Activation

`scripts/deploy_front.py` is for the existing `/var/www/html/orbit` installation.
Run it on the production host from a clean checkout at the exact approved SHA:

```bash
python3 scripts/deploy_front.py --revision FULL_40_CHARACTER_SHA
sudo python3 scripts/deploy_front.py --revision FULL_40_CHARACTER_SHA --apply
```

The first command is read-only. It checks that existing public entry pages match the
local web root, that the expected CSP is present and that the public snapshot is
current. Activation prepares `/releases/<SHA>/` containing only allowlisted
static assets, then checks every asset's HTTPS body and MIME type before swapping
the four entry pages (app, legal, FR guide, EN guide) with atomic file replacements. Each page references one
complete immutable asset version. A public `orbit-release` meta tag identifies
the exact source SHA. Existing `app.js`, `app.css`, logos and data stay untouched.

A new documentation page must return HTTP 404 before its first deployment.
Rollback removes newly created pages and restores existing ones. Earlier
two-page backups remain usable.

Original entry pages and a hash manifest are saved under `/var/backups/orbit/`.
The command prints the exact rollback instruction before activating. A failed
post-activation public check automatically restores the original pages. Manual
rollback refuses to overwrite a subsequently modified or newer release:

```bash
sudo python3 scripts/deploy_front.py --rollback BACKUP_DIRECTORY_NAME
```

No Apache reload, service restart or provider request is made. Changes to the
Python collector in the repository are **not** installed by this front-only
release. Plan a separate collector update after inspecting the current service
and environment on the host. Do not delete immutable release assets while old
tabs or rollback entry pages may still refer to them.

## Security Summary

- No key in the browser, no client-side third-party call, no user IP leak to data
  providers.
- CSP `default-src 'none'`; `script-src 'self'` (external app.js, no inline);
  `connect-src 'self'`. Logos and data are same-origin.
- Unprivileged and strongly sandboxed builder (ProtectSystem=strict,
  MemoryDenyWriteExecute, SystemCallFilter, a single writable path), HTTPS-only,
  logo host allowlist, bounded response size, atomic writes.
- FRED/CoinGecko keys live in `/etc/orbit/orbit.env` (640), injected
  by systemd, never on disk where the front can access them.

## Coordinated collector and documentation release

This release changes the collector and the frontend. A frontend-only update
does not update the collection process. From a clean checkout on the production
host at the full approved SHA, run:

```bash
python3 scripts/deploy_release.py --revision FULL_40_CHARACTER_SHA
sudo python3 scripts/deploy_release.py --revision FULL_40_CHARACTER_SHA --apply
```

The administrator enters sudo personally. The first command is read-only. It
checks the existing `/opt/orbit` collector, service user and hardening, active
timer, exact Git revision, public pages, CSP and market snapshot. A mismatch
blocks activation instead of rewriting the host configuration.

The collector uses Python's standard SQLite module. The service creates
`.orbit-indicators/v1.sqlite3` under its existing output directory (directory
0700, database 0600). Keep this private state off the web and out of release
archives, protect the volume and backups with encryption at rest and observe
the [CoinGecko API terms](https://www.coingecko.com/en/api_terms), including
purging stored data on termination. The original rolling tables expire entry prices
after seven days, event statistics after 30 days and daily changes/turnover
after 90 days plus the current sample. The current daily anchor is retained
for calculating the next change. Research uses the same market observations.

### Research release and integrity

Use the ordinary coordinated `deploy_release.py` procedure above. Do not
reinstall or restart a running pilot. The first successful research transaction
captures remaining legacy entries, daily rows, events and their original
metadata before any rolling deletion. These rows remain separate from
prospective results. Nothing reconstructs data that had already expired.

The private ledger has no automatic expiry while the data license permits
retention. It grows over time. Monitor disk use and reserve space for SQLite,
its transaction journal and encrypted backups. Use a consistent SQLite
backup, never a copy taken during a write. Neither the database nor provider
data belong in Git, release packages or the document root. Restrict backups
like the original and purge them with the data if required.

Each frame includes a version, sequence and receipt time. The chain hashes
the 32 previous digest bytes (initially zero) followed by canonical UTF-8 JSON
before compression. UTC seals cover the previous day's final frame, even
when the day was partial. Gap counts cover recorded failures only. A silent
outage leaves no records. Retain the public SHA-256 separately to detect
truncation or rewriting. An administrator with write access could replace
the entire store and unanchored hashes.

The collector fetches [l0g risk](https://l0g.fr/api/v1/risk.json) at most
once per 15 minutes after the early quote publication. A later market
observation can use that context for up to 30 minutes from generation.
Unavailable context does not block quotes. No new CoinGecko call is made.

After activation, run from the repository root.

```bash
python3 scripts/verify_collection.py --research --radar --observatory --sentiment
sudo /usr/bin/python3 -B -m scripts.research_report
```

The public check requires two distinct market and ledger advances and validates
the Radar and Observatory blocks on each read. Zero reports before the first UTC close and zero
hours before the first hour boundary are valid. No extra service or provider
calls are required. The collector resumes a running wave from actual earlier
ledger inputs and never changes historical records. Pre-Radar replay shows
only previously recorded signals. Closed reports and hourly observations are
cached in the private SQLite metadata. Monitor response size against the 6 MB limit.

Observatory runs inside the existing Research transaction. The first upgraded
collection creates an append-only `observation_results` table in the private SQLite
store. The read-only chain check verifies the settled values against the ledger.
Monitor the additional rows and index sizes when planning backups. The public block
starts a new prospective series at activation. Previous ledger frames may fill
the descriptive hourly chart and resume a wave, never new results. Zero matches
and unknown correlation or alert status can be valid during initial collection.
If the US context is unavailable, asset matches stay empty and other readings continue.
The release backup includes the new Python module. Rollback preserves the database,
including recorded windows. Keep the existing Bluesky pilot and timer unchanged.

For a private replay at an exact timestamp add `--at 2026-12-12T19:00:00Z`
to the read-only check. The result uses the latest observation within ten
minutes at or before that time, or null if none exists. Include the timezone.

The two-advance check reads only the public snapshot. The
private read-only check streams and verifies the entire chain and daily
counts. Add `--anchor HEX_DIGEST` for a previously recorded public fingerprint
or `--day YYYY-MM-DD` for a private daily breakdown. A rollback leaves the
store in place. Earlier collectors can only record fields available in their own version.

The Demo postflight requires a versioned indicator block matched to the
market fetch. On subsequent local statistics failures the collector logs
`ORBIT_INDICATORS unavailable` and continues publishing quotes. Check the
private directory permissions, free space and SQLite availability. Do not
replay old data or change timestamps. A rollback restores the previous modules
and leaves this private versioned store outside the release.

Activation takes the shared deployment lock and checks output paths without
printing credentials. It saves the collector, validator and any legacy Kraken
worker and units. Activation pauses the crypto timer and waits for an in-flight
collection. It stops and disables `orbit-xstocks.timer`, stops its service,
removes both unit files and `collect_xstocks.py`, reloads systemd, then installs
the crypto-only builder and validator. The previous unit state is recorded before
any change so failures can restore it. Private token caches and logos remain
outside the web root; the builder never reads the token caches.
A quiet minute prevents an immediate extra burst after the preceding production
collection. The existing service collects with its own provider environment.
The new snapshot must pass the schema validator, contain only crypto assets and
have a successful crypto collection within its supported freshness bound before publication (3 minutes for legacy, 7 minutes for Demo). Demo additionally requires at least 90% of prices dated within 10 minutes, including Bitcoin, and at least 20 assets.
The timer configuration remains unchanged. Before resuming it, including after
a rollback to a legacy collector, the script honors a recorded provider cooldown.
It waits at most 30 minutes at this recovery step. A longer or malformed cooldown
leaves the timer paused with an explicit message for the administrator; it never
shortens the provider deadline or silently forces another request.

The command prints one full rollback command **before replacing the collector**:

```bash
sudo python3 scripts/deploy_release.py --rollback COLLECTOR_BACKUP_NAME
```

Backups live under `/var/backups/orbit/`. Rollback checks file hashes and refuses
to overwrite a newer collector or frontend. It restores the previous collector
and entry pages, restores/removes Kraken units to their previous state, and
restores the prior timer enablement, leaving generated data and immutable assets in place. It does
not copy preview snapshots or provider credentials to production.

After activation, verify `/`, `/legal/`, `/docs/` and `/docs/en/` all expose the
approved `orbit-release` SHA; compare the served immutable assets with that
checkout. Verify crypto quotes and original observation times, source status,
favorites, FR/EN navigation, mobile layout, CSP, no cookies
and no third-party browser requests. The guide pages require no JavaScript.

After activation, the public check requires two crypto collection renewals
(up to fifteen minutes, no provider API calls):

```bash
python3 scripts/verify_collection.py
```

It rejects failed collections, regressing source dates, collections beyond their supported freshness bound and any remaining token or xStocks source. Demo also checks original quote dates and coverage. A new file date alone
cannot pass. Check the retired units are inactive and disabled on the host:

```bash
systemctl is-active orbit-xstocks.service orbit-xstocks.timer
systemctl is-enabled orbit-xstocks.timer
```

`inactive` / `not-found` are expected, with a nonzero command exit status.
The crypto timer, provider environment, macro settings are preserved.
Validate both minute limits and monthly credits for the actual CoinGecko plan.

## CoinGecko HTTP 429 recovery

A 429 is provider backpressure, not evidence of bad authentication.
[CoinGecko documents](https://docs.coingecko.com/docs/errors-and-rate-limits)
that unsuccessful requests also count toward minute limits, so immediate
retries can extend the problem. Do not loop over manual service starts.

The collector saves only `retry_at` (a UTC epoch second) and `failures`
(a bounded integer) in `/var/lib/orbit/.coingecko-rate-limit.json`, mode 0600.
The file is outside the web root and ignored by Git; it contains no URL,
provider response, key or environment value. All CoinGecko endpoints share
this cooldown, which survives timer invocations.

`Retry-After` accepts seconds or an HTTP date, following
[RFC 9110](https://www.rfc-editor.org/rfc/rfc9110.html#name-retry-after).
Without a usable header, waits progress through 120, 240, 480, 960 and
1800 seconds. A supplied longer delay is preserved. Success on one market page
does not reset the counter; a completed recovered collection does. During a
market cooldown, previous quote and successful-collection timestamps remain
untouched. The published snapshot reports a failed attempt and its retry date;
non-CoinGecko sources can still update. A new snapshot timestamp is not proof
that a market source succeeded.
The journal contains a bounded status message rather than request details.

Release activation allows at most one delayed retry, exclusively after a
recorded 429. It waits up to three minutes (six for Demo, covering its cache) for that retry and never retries an
authentication, service or schema failure. Crypto collection and dated quote coverage must still pass
validation before the frontend is activated. On failure the previous collector
is restored, and its timer cannot bypass the recorded cooldown. An extended
provider limit remains an operational constraint, not a successful release.

## CoinGecko access refusal (HTTP 401/403)

A recent `snapshot` timestamp does not prove that prices were refreshed. Inspect
`status.coingecko_markets.ok`, `http_status` and `last_success_at`. A 403 is an
access refusal, distinct from a 429 rate limit. The UI shows the HTTP code and
suppresses stale prices, returns and performance colors; original observations
remain unchanged in the snapshot.

After a 401 or 403, only the failed feed pauses for at least 15 minutes, honoring
a longer `Retry-After`. Other feeds continue. Successful market collection keeps
its configured cadence. Do not repeatedly restart the service or bypass the
provider's access control. Test the configured authentication without printing
keys, request headers, environment contents or upstream response bodies.

A working Demo key does not make a one-minute 500-asset schedule sustainable:
check monthly credits as well as per-minute limits before activating it. The
administrator must choose a supported cadence or plan; credentials must stay in
the existing protected environment file.

## Free Demo profile and outage recovery

The confirmed incident was `CG_API_TIER=none` with an existing working Demo key:
unauthenticated market calls returned HTTP 403; the authenticated diagnostic
returned HTTP 200. The release can activate that key without changing its value:

```bash
cd /home/bluetouff/orbit
git pull --ff-only
sudo python3 scripts/deploy_release.py --revision FULL_40_CHARACTER_SHA --demo-250 --apply
python3 scripts/verify_collection.py
```

Run the activation in the existing Zen session. The administrator enters sudo
personally. Use `&&` between these commands to stop on any failure.
`--demo-250` allows an unavailable market feed during the initial recovery
preflight only: the generated public file must still be recent, served entry
pages must match disk, and all service, path, CSP and revision checks remain.
Postflight is strict: the market collection must succeed after activation starts,
with the Demo policy and sufficient recent original price timestamps. A recent
file alone cannot pass. A failure restores the collector, profile and frontend
before the timer resumes.

The new root-owned `/opt/orbit/collection.profile` contains only `demo-250-v1`.
It selects Demo authentication, at most 250 assets, a 300-second market interval
and a 3600-second global interval. `/etc/orbit/orbit.env` is neither rewritten
nor copied into the backup; the API key remains there. Other provider settings
are preserved. Later releases preserve the profile even without `--demo-250`.
Use the printed activation rollback to remove it and restore prior behavior;
older rollback manifests that do not track the profile are refused while it exists.

The schedule uses approximately 9,827 calls in 31 days (8,928 market + 744 global + 155 vote requests),
before manual/additional calls. [CoinGecko lists 10,000 monthly Demo calls](https://www.coingecko.com/en/api/pricing).
All Demo requests reserve one entry before the network call in
`/var/lib/orbit/.coingecko-budget.json`, protected by a process lock. The private
ledger contains only the UTC month and request count. Optional vote calls must leave
enough credits for all remaining market and global requests plus 96 calls.
If necessary, votes pause until the next UTC day and the reserve is checked again.
The conservative health projection includes five calls for each remaining UTC date.
Failed requests count
conservatively. At 10,000, CoinGecko requests stop until the next UTC month;
the interface reports the budget and data unavailability.

The ledger starts when enabled and cannot know previous consumption or usage
by other applications using this key. Check the provider dashboard for the
account total. Never delete the ledger to retry: corrupt, future-dated or unsafe
state blocks requests. Keep it when deploying or rolling back. The guard limits
Orbit requests; it does not guarantee upstream availability or remaining credits.

Demo collection becomes stale after 420 seconds (300-second cadence plus
120 seconds of scheduling tolerance). Individual prices require provider dates
within 600 seconds. Global context expires after 3720 seconds. Arbitrary `ttl`
values in a snapshot cannot extend these fixed policy limits. Failed feeds
remain unavailable immediately, regardless of age. Old quotes keep their dates
and are never used for colors, returns, filters or signals.

## Runtime health, coverage and budget alerts

Every market refresh checks distinct normalized assets before either public
write. The minimum is 20 (or a smaller explicitly configured legacy universe),
and at least 90% of the previous universe, bounded by the configured target.
Demo also requires at least 90% recent quotes and current Bitcoin. A failed
check retains the previous full universe with its original dates and marks the
market feed unavailable. Never clear the previous snapshot to bypass this guard;
investigate the provider response or an intentional universe change.

The collector writes `/var/lib/orbit/.orbit-health.json` with mode 0600. It
contains operational counts, times and fixed issue codes. `ORBIT_HEALTH`
journal entries appear on state/issue changes and recovery. This provides local
alerts; no email, webhook or third-party notification is configured.

```bash
sudo -u orbit python3 /opt/orbit/orbit_health.py
journalctl -u orbit-snapshot.service --grep=ORBIT_HEALTH --since=today --no-pager
```

The offline command recomputes freshness at invocation time and exits 0 for
healthy, 1 for warning, 2 for critical. An existing monitor can poll it without
provider requests. A stored report alone does not prove that a stopped collector
is healthy; use this command or public freshness checks.

Budget projection adds scheduled requests remaining in the current UTC month
to recorded reservations. Above 9,500 projected requests it warns about low
margin; at 10,000 projected requests it warns of exhaustion risk. The hard cap
remains 10,000. Missing, corrupt or future-dated ledgers are unknown, never zero.
The projection excludes manual future requests and cannot know requests made
elsewhere or before ledger creation. The five-minute cadence is unchanged.

`orbit_health.py` is backed up and restored with the collector. Private ledger
and health reports are not copied into public release assets.

## Private Bluesky pilot

`scripts/deploy_sentiment.py --revision <full SHA>` runs read-only checks for
the normal release and separate pilot. Run with `--apply` as administrator to
activate both. The optional `--install-client` flag permits installation of
Debian's `python3-websockets` package if missing, with upgrades and removals
disabled. The quote builder remains standard-library only. The wrapper validates
the unit, uses the standard backed-up release procedure, and only then enables
`orbit-bluesky.service`. A later pilot failure does not roll back a verified
market release. A conflicting unit, override or modified script blocks activation.

The [Jetstream v2](https://github.com/bluesky-social/bps-website/blob/main/docs/jetstream.mdx)
consumer receives public post commits. It has a dynamic systemd identity, no
provider credentials, no access to the snapshot directory or web root, a 128 MiB
memory limit and a 25% CPU quota. Readiness requires a valid fresh event.
The feed includes posts outside the sample. Check received byte counts for
bandwidth consumption. The service reconnects with delays up to five minutes.
Short interruptions resume from the last sequence. Longer gaps are left visible.
It stops after 14 consecutive 24-hour windows from the first service launch.
Reboots and subsequent invocations preserve that deadline.

```bash
systemctl show orbit-bluesky.service -p ActiveState -p StatusText
python3 scripts/verify_collection.py --sentiment
sudo python3 -m json.tool /var/lib/orbit-bluesky/report.json
```

The report and checkpoint are private (0600). A checkpoint contains keyed
digests for deduplication, record changes and author counts in the current
window. The key rotates every 24 hours. Raw text, record keys, handles and
author identifiers are never written. Updates and deletes revise the open
window. Completed windows retain aggregates only. Inspect the aggregate
report alone. No browser or public snapshot reads either file.

BTC, ETH, SOL, LINK, TAO, XRP, DOGE, ADA, AAVE and UNI are the fixed sample.
Ambiguous tickers require a cashtag. The local English and French keyword
rules abstain on ambiguous, multi-asset and unrecognized opinions. Promotions
and lists of more than three assets are filtered. A repeated normalized text
counts once for tone. Authors with conflicting views or over ten posts on
one asset are excluded from its directional balance. Each remaining author
counts once. Share is the fraction of tracked asset mentions. Relative mentions
use the median of seven preceding covered windows with a nonzero baseline.

Each window reports counts, errors, traffic, process CPU seconds and peak
resident memory (KiB on Linux). Coverage requires at least 90% active time
and no overflow above 20,000 retained matches per window. A private balance
requires 30 distinct classified authors for that asset in a covered window.
It is the bullish minus bearish count divided by all classified authors.
These gates measure availability. Classification accuracy requires a separate
review. No automatic publication or signal-journal insertion occurs at expiry.

For private analysis on demand, run
`sudo /usr/bin/python3 -B -m scripts.research_report --bluesky` from the checkout.
Only the aggregate report is read. Baskets are asset mention proxies for
AI, DeFi, oracles, networks, memes and Bitcoin. RWA is uncovered. Mentions
can overlap across assets, so never sum authors. The first seven complete
covered windows provide a baseline. Activity doubles at a ratio of two to
that median. Cooling requires the preceding window to be at least twice
the baseline and the current one at or below it. A zero baseline, missing
coverage or an unfinished window provides no classification. USD moves
during and after each window require archived endpoint quotes within ten
minutes of the pilot boundaries. Missing endpoints stay empty. Do not
distribute the report or infer predictive performance from this short pilot.

To stop the experiment independently, including before a full rollback, run
`sudo systemctl disable --now orbit-bluesky.service`. Use the printed
collector rollback command for the coordinated snapshot and front release.
Keep the private checkpoint intact so a restart cannot extend the pilot.

## Hourly Bluesky attention

This continuous reader is independent of the completed private pilot. It
requires the existing verified pilot module and Debian client. Use a clean
checkout at the reviewed full revision. Run the normal release only through
this wrapper on first activation. It waits for a verified event before
switching the market code, preserves the existing market schedule and
provider profile, and stops a newly started reader if the release fails.

```bash
rev=$(git rev-parse HEAD)
python3 scripts/deploy_social.py --revision "$rev" &&
sudo python3 scripts/deploy_social.py --revision "$rev" --apply &&
python3 scripts/verify_collection.py --bubbles --social --sentiment
```

Check service health with `systemctl show orbit-social.service -p ActiveState -p StatusText`.
The private hourly history records failures by region and category. No message
bodies or account names are logged. A gap or a saturated hour cannot contribute
to the baseline. Only the current hour uses keyed identifiers. Completed hours
retain aggregate counts for up to 90 days. The separate runtime handoff expires
after 150 seconds. The original pilot checkpoint and report stay intact.

The attention baseline uses the last 24 qualifying hours among the previous 30.
Read the [guide](web/docs/en/index.html#docs-map) for the signal definitions.
Research requires both quotes to be dated at or after the hour boundary and
observed within the first ten minutes. Consecutive identical signals for an
asset count once. Each episode has three deadlines measured from detection.
Returns use USD and, for other assets, compounded performance relative to BTC.
The history omits medians below ten measurements or 80% coverage. Hourly
counts expire independently of the ledger's record of episode starts.

Directional labels remain private. Evaluate a separate, independently
annotated holdout locally with `python3 -I scripts/evaluate_tone.py` via stdin.
Use one JSON object per line with only `text` and `label` (bullish, bearish,
neutral or unknown). Review each class's support, precision, recall and
abstentions, including ambiguous multilingual messages. The command emits
only aggregates. Keep inputs and results outside Git. Test examples cannot
establish accuracy on live posts. No automatic publication gate uses them.

For rollback stop the independent reader with
`sudo systemctl disable --now orbit-social.service`. Use the full rollback
command printed during activation to restore the previous market release
and front. A missing reader disables current attention without stopping
market collection or evaluation of already opened episodes.

## Orbit Pulse and sampled venue comparisons

Use the full release script for the first activation. The collector installs
`orbit_spreads.py` and the front adds `pulse.js`. Check two successive renewals
with `python3 scripts/verify_collection.py --bubbles --social --sentiment --spreads`.
The last flag checks the public schema and reports counts separately. Zero
eligible comparisons is a valid result.

On the free CoinGecko Demo profile the existing staggered daily vote calls
request [tickers](https://docs.coingecko.com/demo/reference/coins-id) for BTC,
ETH, SOL, LINK and TAO. Request counts, quota reserve and cooldowns are unchanged.
The responses are larger. If votes already ran today, wait for the next UTC
rotation. Never clear a checkpoint or force a request to populate Spreads.

Skip Connect (Slinky) is optional. No sidecar, chain node, hosted API, port,
extra job or subscription is installed. When an operator already has a trusted
Connect export, provide a regular, read-only UTF-8 Prometheus file at
`/run/orbit-connect/metrics.prom` in a directory outside web roots that the
collector cannot write. Refresh it atomically. The reader skips links, stale
files (over 300 seconds), and files over 2,000,000 bytes. It joins
`side_car_provider_price` and `side_car_provider_last_updated_id` on listed
providers and direct asset/quote IDs. A timestamp marks provider ingestion.
Unsupported mappings and incomplete data stay unavailable. No provider payload,
raw price, path or URL is sent to browsers.

The Connect reader samples at most once per 300 seconds. Each asset keeps up to
31 accepted observations per source. Only current pairs with compatible quotes
and at most 60 seconds between timestamps qualify. Verify venue coverage and
publication rights for any independently supplied export before enabling it.

### Optional private seven-day study

This standalone service never feeds the public Connect reader. It has no web
route, provider key, new CoinGecko Demo call, public listener or blockchain node.
The public release scripts do not install it. Verify the terms applicable to your
use of the [Coinbase](https://www.coinbase.com/legal/market_data) and
[Bitstamp](https://www.bitstamp.net/api/) data, including derived observations,
before considering any distribution. The study ends without publishing anything.

From a clean checkout of the intended revision on a supported Debian host, run
as the normal operator. The installer checks the exact revision and verifies
the pinned [Slinky release](https://github.com/dydxprotocol/slinky/releases/tag/v1.3.6)
before extraction. The only administrator step installs and starts this study.

~~~sh
(
  set -eu
  rev=$(git rev-parse HEAD)
  archive=$(mktemp)
  trap 'rm -f -- "$archive"' EXIT
  python3 -I -B scripts/deploy_slinky.py --revision "$rev" --download > "$archive"
  sudo python3 -I -B scripts/deploy_slinky.py --revision "$rev" --apply < "$archive"
  systemctl show orbit-slinky.service -p ActiveState -p StatusText -p MemoryCurrent
)
~~~

For a running v1 through v5 pilot, use the following command at the exact
new checkout instead of a fresh install.

~~~sh
sudo python3 -I -B scripts/deploy_slinky.py --revision "$(git rev-parse HEAD)" --upgrade
~~~

It checks the previous release, installed executable digest, unchanged unit
and active deadline. The upgrade waits for an idle part of a five-minute slot,
restarts only the private service and checks the deadline, raw counters and existing verified count.
On activation failure it restores the prior modules and starts the old service.
A repeat at the same revision verifies the installation without restarting.
No new archive, paid endpoint, additional daemon or public deployment is needed.
The v6 status preserves the cumulative verified Slinky count. A previous v2 verdict
is never presented as a current control. Allow one cycle before checking
current market states. To see the latest private summary and rejection reasons
without sending data to a server, run the following in the same checkout.

~~~sh
sudo cat /var/lib/orbit-slinky/report.json | python3 -I -B scripts/slinky_report.py
~~~

Rejections are counted by cause and venue. Several causes can describe a single
sample. A missing raw pair is outside this denominator. The v2 checks retain
their recorded reasons, even when the new breakdown is more specific.
The CLI and bubble detail distinguish trades not requested (no comparable
Slinky pair and no alert), unavailable or invalid feeds, empty trade windows,
stale executions, and prices missing or outside the matching window. The
last comparison is dated and taken from the latest 24 raw samples. It can
predate the current check. None of these diagnostics triggers another request.

Stop early with `sudo systemctl disable --now orbit-slinky.service`. The first
start fixes the end time 168 hours later. Reboots and reactivation keep that
deadline. Missed five-minute slots are not backfilled. The private directory
retains a SQLite database and a small report for review. Keep both outside
web roots and source control. Read the report with
`sudo cat /var/lib/orbit-slinky/report.json`. To inspect a private copy locally,
run `python3 scripts/preview.py --slinky` on your workstation, open
[the bubble preview](http://127.0.0.1:8767/web/?view=bubbles) and use
**≠ Fragmentation**. File selection stays in browser memory. The preview
accepts v5 and v6 reports. Keep the existing raw study, the review database and
all reports private. Never publish them in the static site or public export.

The original study retains every accepted raw gap. Historical v1 flags are
superseded. There is no retrospective qualification by receipt time. The
separate review.sqlite database uses the original study start, independent
cooldowns and only newly checked evidence. Per series, count and history
are raw, checked counts reviewed raw samples, verified_count and verified
are confirmed matches. Both histories show up to 24 samples. Only verified
observations enter ranks, streaks and episode outcomes. A missed check
interrupts the streak. An empty result means insufficient evidence.

An orange ring indicates an unusual verified divergence on live 24h bubbles.
A dashed violet outline indicates a transfer disruption and a red dot signals
a trading restriction or stale quote. Marks expire within five minutes and
never appear during replay. The asset dialog shows the age at the check,
source and incident history, including links to the official notices.

### Reading recovery on private bubbles

The CLI and the local bubble preview can still read a v5 report. Only a
v6 collector can add the TAO follow-up described below. Reload
the preview and select a recent report. The file is a snapshot, not a live
connection. Repeat the import to see a later check.

- An observed halt, transfer interruption, fragmentation or confirmed
  reopening enables follow-up for that USD pair. Announcements alone and
  unchecked DEX pairs do not qualify. Existing active alerts take precedence.
- A question mark indicates missing evidence. The first qualifying cycle
  shows ½. A check mark requires **two consecutive eligible pairs
  strictly below 10 bp** at most 390 seconds apart, with distinct executions
  from the latest observed resumption, transfer restoration or fragmentation
  onset onward. Open service restrictions prevent confirmation. The ordinary
  Slinky path also requires its price clocks to close. Historical price
  convergence can occur while transfers are still restricted.
- Gaps in coverage, new restrictions or a spread of 10 bp or more remove
  confirmation. A prior check mark does not establish continued recovery.
  The dated assessment remains in the details after marker expiry. It
  describes observed conditions on Coinbase and Bitstamp, not transfer
  availability elsewhere or a forecast of the asset's return.

### TAO/USD follow-up in v6

The private summary and bubble detail show raw coverage, verified Slinky
coverage and coverage including direct checks, each over all recorded cycles.
The source counters start with the first v6 diagnostic. They count cycles
with a fresh USD update from each venue during the existing Slinky session.
Two updates in one cycle do not necessarily form a valid pair. The age of
the latest unrestricted comparison is measured at report time.

- After a recorded incident and the end of observed restrictions, first
  use verified Slinky pairs. If a Slinky price fails to match, independently
  compare eligible executions in the already downloaded trade histories.
  The original rejection remains in the report.
- If no comparable Slinky sample or trade histories are available, wait
  15 minutes after the latest restoration, eligible pair or probe. Check
  Bitstamp first and only request Coinbase if Bitstamp has a usable new
  trade. After a first reading strictly below 10 bp the next five-minute
  cycle can check immediately. Confirmation stops probing for that incident.
- Keep both markets open and unrestricted. Pair by time, independent of price.
  Discard ambiguous same-second prices, trades older than 300 seconds, mismatches
  over 60 seconds and repeated executions. A missing input gives no reading.
- The two venues share a persistent budget of eight extra HTTP attempts
  per rolling hour, including failures. Provider cooldowns and the original
  20-second audit deadline apply. No new polling loop or API key is needed.
- Direct comparisons run after the raw and ordinary review commits. They
  stay in separate review tables and can confirm TAO recovery alongside a
  verified Slinky pair. They never enter raw history, verified counts,
  Slinky convergence times, baselines, rankings or event returns. A dated
  recovery can therefore coexist with a pending Slinky convergence time.

### Reading private market states

- Trading is open, restricted, halted or unknown. The initial headline is
  applied first, followed by dated updates in time order. Trading and transfers
  change independently. A limit-only order book can match trades. A monitoring
  notice alone cannot qualify an ordinary gap. See the [product flags](https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-all-known-trading-pairs).
- The review database records changes of market state, order mode or transfer
  restrictions from v3 onward. The report shows the last 24 transitions and
  12 reopenings per asset. An older announcement is kept separately from the
  first confirmed observation. A reopening requires a recent execution after
  an observed halt or explicit reopening notice, with matching allowed.
- The ≠ mark identifies a gap of at least 10 bp observed during a trading or
  transfer restriction. Both executions must still be fresh, aligned, distinct
  from previously counted executions and matched by price. A halt, stale quote,
  unknown status or missing trade cannot generate this mark. This association
  does not establish a cause or an executable opportunity. Restricted gaps are
  stored separately and never enter ordinary spread statistics.
- The private upgrade keeps the five-minute cadence and adds no dependencies.
  No data leaves the pilot through the public release path.

### Orbit Fragmentation

The private summary and bubble detail use all matched USD gaps of at least
10 bp under restriction since v3, including observations outside the 24-row
preview. The latest premium is dated. Its direction is read from the matching
raw slot. The maximum and median are unsigned magnitudes. The fraction counts
how often the latest higher venue was higher. These are sample counts, not time
spent above the other venue. No missing cycle is interpolated.

Three clocks can finish independently. Each shows up to 12 recent episodes.

- Trading on each venue runs from the first observed halt to the first
  qualifying fresh trade observed after trading resumes. A reopening detected
  without a known halt has no observed downtime estimate.
- Price convergence runs from the first restricted gap of at least 10 bp
  to the second consecutive matched reading strictly below 10 bp. Missing
  slots, invalid trades or more than 390 seconds between checks break the
  two-reading sequence. Another halt interrupts the episode. The reopening
  log separately shows time to that threshold from a confirmed reopening,
  requiring both readings after detection.
- Transfer recovery runs from the first observed restriction until both
  deposits and withdrawals are explicitly enabled on that venue. Bitstamp
  requires both wallet flags and a clear transfer check. Coinbase requires
  a dated restoration of both directions on the corresponding incident.
  Silence or a missing notice cannot confirm recovery.

Dated service updates with both endpoints can supply a separately labelled
announced interval. An observation time is never subtracted from an announcement
time. Observations reflect five-minute sampling and gaps in coverage. Pending
measurements have no duration and are censored at the original deadline.

The v4 upgrade adds a price_only table to the review database. Matched prices
under monitoring or restrictions can confirm convergence even when transfers
remain blocked. They never enter ordinary spread ranks, streaks or outcomes.
Previously rejected trades are not reclassified. DEX observations remain raw.

### Reading the v5 timeline and reaction study

The private preview and asset dialog show the last 16 observed events per
asset. Select a ticker, filter by trading, prices or transfers and choose an
event on the timeline. The terminal shows the latest six. Both summaries
cover the full pilot. A large live bubble shows the higher venue and its
premium, smaller bubbles retain ≠. The toolbar identifies the widest current
restricted gap. A dated historical premium remains available after expiry
without a live marker.

- Count the first observation of each trading halt, confirmed resumption,
  transfer disruption or restoration, fragmentation onset and convergence.
  Merge simultaneous events of the same kind for an asset. Repeated gaps
  during one episode are not new events. Announcement-only intervals are
  informational and excluded from reaction statistics.
- Use existing CoinGecko observations from the raw study, with asset and
  BTC timestamps aligned within 60 seconds. Start at the first comparable
  quote at or after detection, received within ten minutes. For +1h, +6h
  and +24h, both source timestamps must advance by the requested duration.
  Accept the first such pair received within ten minutes of the earlier
  target. No interpolation or backfill. Report USD returns and the change
  in the asset/BTC ratio, omitting BTC relative to itself. Pending, missing
  and beyond-study results never count as zero returns.
- A move is unusual if its absolute USD return strictly exceeds the nearest
  rank 90th percentile for the same asset and horizon. Use at least 24
  comparable earlier windows with both quotes received before detection,
  counting each source start timestamp once. Short histories can still
  show returns but cannot classify a move. The aggregate median uses all
  measured returns. Only ranked returns enter the unusual fraction. Windows
  can overlap. These are descriptive observations, not causal estimates.
- The separate legacy incident log retains the quote from the detection
  cycle. It can differ from the first post-detection quote on the timeline.
  The v5 upgrade recalculates from recorded evidence without rewriting
  either database or changing collection cadence, endpoints or deadline.

- Five USD series compare Coinbase with Bitstamp via short Slinky sessions.
  The times represent provider updates. The private check runs only after
  the raw commit, for at most 20 seconds. It uses two official active-incident
  feeds ([Coinbase](https://status.coinbase.com/api/v2/incidents/unresolved.json),
  [Bitstamp](https://status.bitstamp.net/api/v2/incidents/unresolved.json)),
  three bulk market and transfer checks and at most ten bounded trade queries
  per cycle. A provider failure or restriction prevents confirmation. Treat
  announcements as detected incidents, never as proof of unrestricted transfers.
  Bitstamp exposes separate deposit and withdrawal flags. Coinbase transfer
  warnings rely on its incident notices. No transfer is attempted.
- Check each price against [Coinbase trades](https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-product-trades)
  and [Bitstamp transactions](https://www.bitstamp.net/api/). Match the exact
  USD price within the 60 seconds ending at that provider update, at whole-second
  precision. The trade timestamps must themselves be within 60 seconds, fresh
  within 300 seconds and newer than the previous verified pair. A flat price
  with fresh trades is valid. Sparse or truncated trade history can reduce coverage.
- The private report lists up to 20 recent incident conditions per asset, including
  the announcement when available, first and last detection, and clearance
  observed on a successful check. The +1h, +6h and +24h USD and BTC-relative returns
  use Orbit quotes at first detection and the first aligned quotes in the ten
  minutes after each horizon. Missing data stays missing. The returns do not
  establish that the incident caused the move.
- Two independent USDC series alternate every five minutes. They match native
  ETH or LINK on Ethereum using [pool swaps](https://api.geckoterminal.com/docs/index.html)
  of at least 100 USDC and the nearest of up to 1,000
  [Binance public trades](https://github.com/binance/binance-spot-api-docs/blob/master/faqs/market_data_only.md).
  The pool and token addresses are fixed. Quota errors pause both series for
  at least 15 minutes. A missing or unsuitable trade gives no measurement.
  These series remain raw only because the public trade feeds do not verify
  the full transfer path. They cannot trigger a fragmentation marker.
- Times may differ by up to 60 seconds and observations expire after 300
  seconds. Gaps are 10,000 × (high / low − 1) basis points. A new episode
  requires two consecutive gaps of at least 10 bp in the same direction,
  the latest strictly above at least 95% of at least 12 previous measurements
  in that series in the preceding 24 hours. An interruption resets the streak.
- Qualification at onset requires a turnover z-score of at least 1 among
  at least 20 dated crypto observations and an absolute 24h move relative
  to BTC of at least 0.5%. BTC itself has no relative qualification.
  Turnover uses log10(1 + 1,000 × 24h volume / market cap). Quotes come
  from the existing Orbit snapshot. Missing context never qualifies.
- At +1h, +6h and +24h, compare all episode starts and their qualified subset.
  Take the first gap and aligned USD quotes independently within the next
  ten minutes. Show median change in bp, median USD and BTC-relative returns
  in percent and their individual sample sizes. Pending, missing and out-of-window
  cases are distinct. These are exploratory observations, excluding fees, depth,
  latency and gas. No executable price or expected profit is implied.
