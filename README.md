# Orbit2

Orbit2 is a l0g Lab watchlist and heatmap for crypto assets.

[Français](README.fr.md) · [User guide (EN)](https://orbit.l0g.fr/docs/en/) · [Guide utilisateur (FR)](https://orbit.l0g.fr/docs/)
Source: [bluetouff/orbit](https://github.com/bluetouff/orbit).
The project is released under the [MIT License](LICENSE).

Privacy-first crypto heatmap, aligned with the other l0g dashboards
(yct/us/euro/energy): a static subdomain served by Apache and fed by a Python
builder running under a systemd timer. **No third-party call from the browser,
no client-side secret, self-hosted logos.**

## Repository Layout

```text
build_snapshot.py            builder (stdlib only): APIs -> /var/lib/orbit/orbit.json + logos
orbit_indicators.py          private daily statistics and tracked signal outcomes
orbit_spreads.py             bounded same-pair comparisons from existing data
orbit_observatory.py         reversal quality, participation, fragility and matched windows
orbit_radar.py               regimes, baskets, reversals, hourly replay and UTC reports
orbit_research.py            prospective cohorts, dated macro context and private evidence
env.example                  template for /etc/orbit/orbit.env
web/
  index.html                 page shell (external assets, strict CSP, no inline JS)
  legal/index.html           legal, privacy and GDPR notice for Orbit2 / l0g Lab
  docs/index.html            French user guide (static, no JavaScript required)
  docs/en/index.html         English user guide
  orbit.svg                  local favicon + brand mark
  app.css                    application styles
  landing.js, landing.css    home and searchable FAQ
  pulse.js                   24h market groups, asset comparison and hourly replay
  core.js                    normalization, source freshness, signal math, import and layout
  observatory.js             signal reliability, local alerts and briefing
  bubbles.js                 BTC-relative bubble layout and signal filters
  radar.js                   Radar views, archive links and local visit comparison
  app.js                     UI (reads ./data.json + ./logos/, 30-45 s refresh)
  icons/                     locally vendored Lucide icons and upstream license
  data.json                  local snapshot link (generated, never committed)
deploy/
  orbit-snapshot.service     hardened systemd oneshot unit
  orbit-bluesky.service      isolated, 14-day coverage experiment
  orbit-snapshot.timer       trigger (about every 30 s; each feed has its own cache)
  orbit.l0g.fr.conf          Apache vhost (strict CSP, data.json + logos aliases)
scripts/
  validate_snapshot.py       validates the public orbit.json contract
  preview.py                 loopback preview using public or local real snapshots
  verify_collection.py       read-only proof of two crypto collection renewals
  orbit_mcp.py               public research tools over stdio
  research_report.py         private read-only ledger verification and pilot review
  deploy_front.py            immutable static release with guarded rollback
  deploy_release.py          coordinated collector + frontend release
  deploy_sentiment.py        guarded release with a separate private Bluesky pilot
RUNBOOK.md                   detailed deployment procedure
```

## Short Version

1. The production Demo profile collects up to 250 cryptos every 5 minutes,
   plus CoinGecko global context hourly. Without a profile, the legacy defaults
   remain 500 assets and a 60-second market cache.
   The builder also collects a Bitcoin sentiment index and daily votes. It downloads
   missing logos in bounded batches and atomically writes `orbit.json` into
   `/var/lib/orbit`.
2. Apache serves `web/` as static files and exposes `/data.json` + `/logos/` as
   read-only aliases outside the web root.
3. The browser only reads same-origin assets. CSP is `default-src 'none'`,
   `script-src 'self'`, `connect-src 'self'`.
4. User traffic never multiplies provider calls: 50,000 visitors read the same
   static snapshot, not the CoinGecko/Alternative.me/FRED APIs.

The snapshot also exposes `status` so the app can distinguish what was really
fed by providers: CoinGecko markets, CoinGecko global and votes, Alternative.me, FRED and logo
warmup.

Step-by-step deployment: see **RUNBOOK.md**.

## Local Preview

For UI development without provider credentials or additional provider API calls:

```bash
python3 scripts/preview.py --port 8767
```

Open <http://127.0.0.1:8767/web/>. The local server reads the existing public
`orbit.l0g.fr` snapshot, cached for 30 seconds, and its public logos. It preserves
source timestamps; failures never generate substitute values. Only web assets
are exposed, not the repository or environment files. It binds to loopback only.

### Build Your Own Snapshot

Clone the repository, then generate a real snapshot. No provider keys are
required for the public CoinGecko endpoint; availability and quotas depend on
the provider. Optional credentials must be supplied through your environment.

```bash
git clone https://github.com/bluetouff/orbit.git ORBIT2
cd ORBIT2
mkdir -p /tmp/orbit-preview
ORBIT_OUT_DIR=/tmp/orbit-preview python3 build_snapshot.py
```

Serve this real snapshot through the loopback-only preview, keeping private
collector caches outside the web root:

```bash
python3 scripts/preview.py --port 8767 --snapshot /tmp/orbit-preview/orbit.json --logos /tmp/orbit-preview/logos
```

Open <http://127.0.0.1:8767/web/>. Opening `index.html` directly is unsupported.

If no snapshot is available, the app displays an unavailable state and retries.
It does not substitute invented prices. Generated snapshots and logos are
ignored by Git.

Crypto pages are published atomically as soon as the complete crypto collection
is ready, before index, vote, macro and logo requests. A second publication
adds that context without changing the crypto collection or price timestamps.

## Watchlists and Signals

- Orbit Pulse groups dated 24-hour returns against both USD and bitcoin. Select a
  group and an asset to inspect its archived observations and signal history.
  The home page preserves the searchable FAQ and support links. Existing
  watchlists open directly; the Orbit logo returns home without clearing them.
  `?view=home` opens that home explicitly. `?view=faq` opens the searchable help page. Favorites retain the `orbit.favs.v1`
  key and are capped at 50.
- French and English cover the app, FAQ, methodology and legal page. The browser
  language is used initially; explicit choices use `orbit.locale.v1` locally.
- Tiles show logos and returns, scaled from each tile's dimensions. Areas follow
  performance by default, or market cap / volume. Selection order stays stable.
- The Signals panel lists anomalies and directional price/activity patterns. Each entry opens its inputs,
  threshold, reference size, source, collection time and methodology.
  Crypto asset dialogs open on signed signal gauges; market history and sentiment
  remain in a separate keyboard-accessible tab. Existing anomaly thresholds
  and formulas are unchanged.
- Snapshot context adds the median return and rising / unchanged / falling
  asset counts for the selected period, across the usable reference universe.
  The displayed coverage includes the denominator and dated-observation count.
  Stale data or fewer than 20 usable returns produce an unavailable state.
- Each eligible crypto asset shows its relative return against Bitcoin (CoinGecko ID `bitcoin`):
  `100 * ((100 + asset return %) / (100 + BTC return %) - 1)`.
  This is not the simple difference of returns. The market-median comparison
  **is** a difference, labelled in percentage points, not percent.
  Missing BTC, invalid returns, a BTC return of -100%, or stale observations
  suppress the BTC comparison. Two supplied timestamps must be at most 60
  seconds apart. Missing observation times remain explicitly collection-only;
  they do not establish synchronous quotes. These are context, not new alerts.
- The crypto reference includes valid crypto assets in the snapshot, including stablecoins,
  not just the visible watchlist. At least 20 valid observations are required.
- Price anomalies use absolute population z-scores above 2. Activity anomalies
  use z-scores above 2 for `log10(1 + 1000 * 24h volume / market cap)`.
  The 24H patterns combine return direction, magnitude and turnover. The signed
  score gap remains available for context. See the [method](web/docs/en/index.html#docs-method).
- Switch map, bubble and list performance between USD and BTC. Breadth excludes BTC
  and uses a common synchronized universe before display filters. A rotation
  compares disjoint BTC-relative periods (first six days and final 24 hours)
  with a ±0.5% neutral band on either interval.
- Current watchlist risk shows 24H USD moves, distance from the high and
  the high-low range relative to the low when the quote fits that range.
  Daily statistics include 7/30-day volatility, volatility breakouts and a
  90-day turnover percentile. Risk uses 30/90-day BTC beta and correlation,
  maximum drawdown, downside resilience and 30-day pair correlations. The
  browser selects watchlist pairs from a shared triangular matrix of up to
  250 eligible assets. Gaps interrupt the required consecutive periods.
- Prices, returns, performance colors and signals are suppressed when market
  collection fails or its age is unknown. The Demo profile allows 7 minutes
  for collection (5-minute cadence plus scheduling tolerance), and requires
  individual prices dated within 10 minutes. Legacy profiles keep the strict
  3-minute boundary and label undated prices as collection-only.
  A malformed supplied timestamp is rejected, not treated as missing.
- **Sentiment** shows the daily [Alternative.me Bitcoin Fear & Greed Index](https://alternative.me/crypto/fear-and-greed-index/)
  and its point changes against the exact UTC dates 7 and 30 days earlier.
  [CoinGecko community votes](https://docs.coingecko.com/demo/reference/coins-id) cover BTC, ETH, SOL, LINK and TAO.
  The date refers to retrieval. The vote count is unknown. Neither feed changes market signals.
  FRED observation dates are separate from collection times.
- [Hourly Bluesky attention](RUNBOOK.md#hourly-bluesky-attention) follows ten assets independently
  of the original 14-day pilot. The 24H bubble filter highlights qualified changes in distinct
  authors. Research measures each new episode at +1H, +24H and +7D. Directional tone stays private.
  New installations need at least 24 qualifying reference hours and one further closed hour.
- Display preferences use `orbit.settings.v2`. JSON import/export stays local;
  imports are bounded to 16 KB / 50 coins and require merge or replace confirmation.
- A private rolling SQLite store tracks new episodes on the full reference,
  excluding BTC as an evaluated asset. Aggregate results compare 24H and 7D
  outcomes with BTC and same-period peers. Pending and missed outcomes remain
  separate. Each group can show the next deadline and up to three recent
  assets with provisional USD changes. The entry prices stay on the server.
  No visitor identifier or watchlist enters this store. Local storage
  remains limited to favorites, display settings and language.
- Asset buttons support keyboard focus, arrow navigation, Enter and native
  dialog dismissal. The UI respects zoom and does not run continuous animation.

No signal is a probability, a trading recommendation or evidence of accumulation.
Browser polling does not change provider cadence. Production timer and provider
plan limits must be checked independently before changing collection frequency.
CoinGecko's [market endpoint contract](https://docs.coingecko.com/reference/coins-markets)
documents the return horizons and `last_updated` field. This field is an upstream
update timestamp, not proof that every constituent exchange traded at that moment.
There is no backtest or independently calibrated predictive-confidence score.

## Orbit Radar

[Market](https://orbit.l0g.fr/#radar) shows breadth, dispersion and first
BTC-relative crossings after widespread weakness. [Sectors](https://orbit.l0g.fr/#sectors)
ranks seven disjoint samples of 48 assets in total. See the [rules and membership](web/docs/en/index.html#radar).
[Visit comparison](https://orbit.l0g.fr/#changes) retains one local snapshot
of watchlist IDs, USD prices, timestamps, signals and market context in `orbit.visit.v1`.
Clearing and disabling it leaves only an opt-out flag. No watchlist data
is included in the public ledger or report downloads.

The additive `indicators.research.radar` v1 block carries `market`, `sectors`,
`wave`, `hours`, `preview` and `reports`. Missing historical fields stay
unavailable. [Replay](https://orbit.l0g.fr/#replay) links to a recorded sequence
with `#replay/SEQ` for the preceding 24 closed UTC hours and the last 30 archived
days. [Daily reports](https://orbit.l0g.fr/#report) use `#report/YYYY-MM-DD`
for closed days with French and English Markdown exports. A day seal covers
the ledger through its final record, including recorded failures. The closing
market observation can have a different hash. The current preview remains
provisional. No external publication or additional provider requests are made.

## Signal observatory

[Briefing](https://orbit.l0g.fr/#briefing) summarizes up to four readings, including
changes since the last visit. Optional browser-only alerts use `orbit.alerts.v1`.
Clearing and disabling visit comparisons also clears alerts. There is no background delivery.
[Participation](https://orbit.l0g.fr/#breadth) compares the full and screened universes.
[Fragility](https://orbit.l0g.fr/#fragility) shows the five measurements separately.
[Reliability](https://orbit.l0g.fr/#reliability) compares cohorts with BTC and matched peers,
by regime at detection. See the [v1 protocol](web/docs/en/index.html#observatory).

The optional `indicators.research.observatory` block has its own `since` and `version`.
* `points` holds up to 24 actual closed UTC hours and the current reading. For each
  universe, the 1h, 24h and 7d entries are [ahead of BTC, measured] or null.
* `quality` covers the current wave and `sectors` covers ranked baskets. `fragility`
  includes five nullable flags and an alert. `study` compares alert and non-alert
  cohorts at 24h and 7d. Opposite conditions can overlap.
* `memory` keys are CoinGecko IDs. Each row gives the current matching group and
  four samples (1h, 24h, 7d, 30d). Each sample starts with valid and missing counts.
  With sufficient coverage it adds USD return quartiles and worst observed drawdown in percent.
* `reliability` groups by signal, horizon and starting regime.
  `nextDue` is the next scheduled measurement or null. A rate needs ten
  measured windows and 80% coverage in the latest 90 matching windows. Trend compares
  the two latest complete blocks of ten. No pre-activation outcomes are inferred.
  The public read-only tools below expose these aggregates by scope and horizon.

## Orbit Research API

[Orbit Research](https://orbit.l0g.fr/#research) reads `indicators.research` version 1 from
[the shared JSON snapshot](https://orbit.l0g.fr/data.json). This is a static read-only
API. Require current market status, matching `indicators.asOf` and a dated BTC quote.
Missing or unrecognized research data means unavailable. See the [method](web/docs/en/index.html#research).

* `observed` is the market retrieval time for this record. `since` is the start
  of prospective tracking. The legacy journal has an independent start date.
* `ranks` uses CoinGecko IDs and the full reference. `recovery` records the first
  observed reversal after broad weakness. `macro` contains only information
  already received at detection from [l0g Lab](https://l0g.fr/api/v1/risk.json)
  ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), selected fields and normalized UTC dates).
* `windows` groups by `kind`, `hours` and `scope` (all, rank third or current
  nominal instrument/level). `n` and `missed` count windows. `nextDue` is nullable.
  Returns are USD percentages, peer gaps are percentage points and wins are
  counts. Scores stay absent for building or limited groups.
* `sequence` and `hash` identify the last market record. `seals` lists the last
  90 closed UTC dates with episode counts, collection counts and recorded gaps.
  Link to `https://orbit.l0g.fr/#research/YYYY-MM-DD` for a dated digest. Cite
  the day and full hash together. A hash is not an external timestamp.

Run `python3 scripts/orbit_mcp.py` from the checkout as a local stdio server.
It supports [MCP 2026-07-28](https://modelcontextprotocol.io/specification/2026-07-28/schema)
and [2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle).
It fetches only the fixed public Orbit feed, caches for up to 30 seconds, and
rejects stale market data. No credentials, account, SQL or local database needed.

| Tool | Required arguments |
| --- | --- |
| `orbit_research` | None |
| `orbit_resilience` | `asset` (CoinGecko ID) |
| `orbit_signal_stats` | `hours` (1, 24, 168 or 720) |
| `orbit_precedents` | `asset`, `hours` |
| `orbit_daily_digest` | `day` (YYYY-MM-DD, UTC) |

## Checks

```bash
node --test tests/*.test.cjs
python3 -m unittest discover -s tests -p 'test_*.py'
node --check web/core.js
node --check web/insights.js
node --check web/radar.js
node --check web/observatory.js
node --check web/bubbles.js
node --check web/app.js
node --check web/i18n.js
```

Optional end-to-end checks use an existing Playwright installation:
`node tests/browser.cjs`, `node tests/experience-browser.cjs`,
`node tests/crypto-only-browser.cjs` and `node tests/docs-browser.cjs` (set `NODE_PATH`
when it is installed outside this repo).
Start the preview on port 8767 first, or set `ORBIT_PREVIEW_URL` to its loopback
origin. Real-data screenshots cover 320px / 390px mobile, desktop and 4K. Failure
tests use isolated synthetic fixtures, never production or preview data.

## Compatibility and licensing

The existing `orbit` service names, paths, public domain and browser watchlist
key are preserved for deployment compatibility. Renaming the product does not
require resetting favorites or changing the production service.

The MIT license covers the repository's software and documentation. Market
data, provider services and third-party cryptocurrency logos remain subject
to their owners' terms; they are not distributed or relicensed by this repository.
See [SECURITY.md](SECURITY.md) for private reporting and contribution checks.

## Documentation and release

The app and legal page link to the user guide in the selected language. The
guides have independent FR/EN URLs, work with JavaScript disabled, and cover
favorites, map controls, source age, crypto
formulas and privacy. Their contents are versioned with the app and deploy
with the same `orbit-release` revision marker.

For an existing installation, use `scripts/deploy_release.py` when changing the
collector as well as the frontend. It validates the host contract and backs up
code and any legacy xStocks units. During activation it stops and disables the
legacy Kraken timer, removes its worker and units, and installs the crypto-only
builder. It validates a new crypto-only snapshot before publishing the four
entry pages with immutable assets. Failures restore the previous code, units,
timer state and affected entry pages. Provider credentials, Apache configuration
and crypto timer configuration are preserved. Unused private token caches stay
outside the web root and are never read by the builder.
The precise administrator commands and rollback procedure are in [RUNBOOK.md](RUNBOOK.md).

CoinGecko 429 responses trigger a shared, persistent cooldown across crypto market
and global requests. The collector honors `Retry-After`, uses bounded
exponential backoff when the header is absent, and preserves quote and successful
collection timestamps. A new snapshot may report a failed attempt and refresh
independent sources. Requests are spaced by at least two seconds within a run.
A failed crypto page never publishes a partial universe or prevents macro
collection.
The private cooldown file contains only numeric transport metadata, is outside
the web root and is ignored by Git. See [HTTP 429 recovery](RUNBOOK.md#coingecko-http-429-recovery)
for deployment waiting and rollback behavior.

## Free Demo collection profile

Activate an existing installation with `deploy_release.py --demo-250 --apply`
plus the exact `--revision` (see [runbook](RUNBOOK.md#free-demo-profile-and-outage-recovery)).
This selects the existing Demo key without changing or copying the secret file.
The root-owned `/opt/orbit/collection.profile` contains only `demo-250-v1`.
Subsequent releases preserve it; the activation backup can restore its absence.

One market request per 5 minutes, one global request per hour and five votes per day represent
9,827 calls over 31 days, before extra/manual calls, against the
[Demo allowance of 10,000 monthly calls](https://www.coingecko.com/en/api/pricing).
The private, locked monthly ledger reserves every Demo request before sending it,
including failed requests. Votes yield to the scheduled market and global requests plus a reserve of 96 calls.
The ledger stops requests at 10,000 until the next UTC calendar month.
It counts only this installation since activation; usage elsewhere or earlier
with the same key is unknown. Corrupt state blocks requests and requires repair,
never an automatic budget reset. Provider limits and availability still apply.

Favorites outside the smaller universe remain saved and are labelled unavailable.
No price is fabricated or redated. Release validation requires a new successful
collection and at least 90% of the returned prices dated within 10 minutes,
including Bitcoin, with at least 20 assets. Each older or undated price remains
unavailable in the interface even when that coverage check passes.

## Bubbles, list and statistical reference

The Analysis menu opens seven analytical tools. Orbit Spreads reuses the five daily CoinGecko Demo responses and can read a local Skip Connect export. The two sources retain separate histories. Missing observations stay unavailable. In Bubbles, bitcoin separates the two groups. Its position adjusts to the space each group needs, and its return stays in USD. Selecting it during replay reads only the archived observation. The blue
counter isolates gains that lag BTC or losses that beat BTC. The 24H view also
marks confirmed rebounds and false starts from Radar. Open the market directly
with `?view=bubbles`. All three layouts preserve the watchlist, horizon and filter.

Signals mode prioritizes agreement or disagreement between BTC rotation, Radar
rebound tracking and price versus activity. Social attention never counts as
directional confirmation. New signals require a comparable prior hourly reading.
Replay uses only dated observations from the historical top 100, with 24H USD
returns for up to 24 closed UTC hours. Missing slots stay empty. Older observations
without a ticker use the archived ID. Return to live restores the current selection.

List search is local to the displayed selection. Unavailable values sort
last, and mobile rows retain price, cap and volume. Divergence filtering is
disabled outside 24H and resets to all assets when the horizon changes.

The optional screened reference excludes a reviewed, partial list of stablecoin
and tokenized-asset IDs. Unknown IDs stay unclassified. The sources, review date,
excluded assets and signal counts under both references are visible in the
composition details. All assets remains the default; neither method has
predictive validation. See the bilingual user guide for the primary sources.

The collector validates coverage before each market publication and rejects
non-finite JSON. Local operational health and budget projections are described
in [the runbook](RUNBOOK.md#runtime-health-coverage-and-budget-alerts).

The deterministic CI browser suite requires only a loopback preview and isolated
fixtures, with no provider traffic:

```bash
npm ci --ignore-scripts
npx --no-install playwright install chromium
npm run test:browser
```

Playwright is a pinned development dependency only. No dependency is added to
the browser application or production collector. Failure screenshots are kept
as CI artifacts for seven days.
