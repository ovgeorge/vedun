Below is a self-contained project plan for an **internal forecasters competition** (forecast tournament) with **staleness-resistant consensus** and a **top‑10 leaderboard**. It’s written as an implementation basis for coding agents.

---

# Internal Forecasting League

## Project plan (Django backend + simple decent UI)

## 0) Goals and constraints

### Goals

1. **Consensus**: show a “current probability” for each question that:

   * updates when someone submits a forecast,
   * naturally becomes less confident / reverts toward a prior when forecasts get stale,
   * doesn’t require users to revisit old questions.

2. **Competition**: identify the **top 10 forecasters** using a **proper scoring rule** on resolved questions.

3. **Low-friction participation**: quick forecast submission (slider), minimal UI, good defaults.

### Constraints / assumptions

* Internal-only, ~100 active users, up to ~20 open questions at a time.
* No real money; points/prizes are possible but are **not required** for correct scoring.
* MVP supports **binary** questions (“YES/NO”). (Multi-outcome can be added later; plan included.)

---

# 1) Product behavior and rules

## 1.1 Entities

* **Question / Market**: a statement with a clear resolution criterion.
* **Forecast**: a user’s probability estimate for an open question.
* **Consensus**: displayed probability aggregated from users’ most recent forecasts, with **recency decay**.
* **Resolution**: final outcome and timestamp.
* **Score**: user’s points from a resolved question (log score or Brier).
* **Leaderboard**: ranked users across resolved questions.

## 1.2 Market lifecycle

Statuses:

* `DRAFT` → `OPEN` → `CLOSED` → `RESOLVED` (or `VOID`)

Key timestamps:

* `open_time`
* `close_time` (forecast submissions stop)
* `resolve_time` (outcome is set)
* Optional: `leaderboard_freeze_delta` (e.g., 24h) to prevent last-second copying/sniping.

Rules:

* Users can submit/update forecasts while `OPEN` and before `close_time`.
* After `close_time`, no new forecasts; market is `CLOSED`.
* Moderator/admin resolves by setting outcome + evidence link/notes.

## 1.3 Forecast submission rules

For binary questions:

* Forecast is a probability `p ∈ (0,1)`.
* UI clamps and backend validates: `p_min ≤ p ≤ p_max`, e.g. `[0.01, 0.99]` (configurable).
* Store every update as an immutable revision.

Optional anti-spam throttle (MVP default: off):

* limit revisions per user per market per hour/day.

## 1.4 Consensus with staleness decay (core requirement)

We compute consensus from each user’s **latest** forecast, with time-decayed weight.

### Definitions

For each user i:

* latest forecast probability: `p_i`
* timestamp: `t_i`
* age: `Δt_i = now - t_i` (in days)

Config per market:

* `half_life_days = H` (e.g., 14, 30, 90)
* prior probability `p0` (default 0.5)
* prior weight `w0` (e.g., 2.0 “equivalent fresh forecasters”)

Weight by recency:

* `w_i = 2^(-Δt_i / H)`

Aggregate in log-odds (more stable than averaging probabilities):

* `logit(p) = ln(p/(1-p))`
* `l_i = logit(p_i)`

Consensus logit:

* `L = (w0*logit(p0) + Σ(w_i*l_i)) / (w0 + Σ(w_i))`

Consensus probability:

* `p_consensus = sigmoid(L) = 1/(1+exp(-L))`

### Freshness/confidence indicators for UI

* `last_activity_at`: most recent forecast time among all users
* `median_age_days`: median age of latest forecasts (unweighted or weighted)
* **Effective sample size**:

  * `Neff = (Σ w_i)^2 / Σ(w_i^2)` (ignore prior or show separately)
* `sum_weight = Σ w_i` (intuitive “fresh forecaster mass”)

**Behavior you get**:

* If people stop updating, `w_i → 0`, and consensus drifts toward `p0` and shows low Neff.
* No need to ping everyone.

## 1.5 Competition scoring (leaderboard)

Use **proper scoring** on resolved questions.

MVP: **Log score** (strict, separates skill faster), with probability clamp.

For binary outcome `y ∈ {0,1}`:

* `p = user’s snapshot probability` (see snapshot rule below)
* clamp: `p ← min(p_max, max(p_min, p))`
* score:

  * if `y=1`: `s = ln(p)`
  * if `y=0`: `s = ln(1-p)`

This yields negative numbers; for “points” UI you can re-scale:

* `s_points = round( A * s + B )`
  where A, B are constants to produce nicer ranges (e.g., A=100, B=0), but keep raw log score stored.

Alternative (optional, bounded): Brier

* `s = -(p - y)^2`

### Snapshot rule (prevents last-second copying)

Pick one and implement it cleanly:

**Recommended MVP**: freeze snapshot

* `freeze_time = close_time - freeze_delta` (default freeze_delta = 24h, configurable per market)
* The forecast used for scoring is: user’s **last forecast at or before freeze_time**.
* If user has no forecast before freeze_time: user is **not scored** for this market.

Why: reduces “wait until late then copy consensus” dominating the leaderboard.

Optional later enhancement:

* two checkpoints (midpoint + freeze) and average the scores.

### Leaderboard eligibility

To avoid “won on 2 questions”:

* require `min_scored_markets >= K` (e.g., K=10 in a season; configurable)
* rank primarily by `avg_score` or `sum_score`, with tie-breakers:

  1. higher `avg_score`
  2. more markets scored
  3. earlier participation (optional)

### Seasons

Create “Seasons” (monthly/quarterly):

* leaderboard and prizes are per-season
* helps reset incentives and handle point economy naturally

---

# 2) Roles and permissions

Roles:

* `User`: forecast, view markets, view leaderboard.
* `Moderator`: create/edit markets, close early (if needed), resolve/void markets.
* `Admin`: user/role management, config, full audit.

Permissions:

* All markets are visible to all internal users by default.
* Optional: restrict some markets to groups (teams) via Django groups.

---

# 3) Technical architecture

## 3.1 Stack

* Backend: **Django** + sqlite
* API: Django REST Framework (DRF) (recommended for coding agents and future frontends)
* Frontend (simple, decent-looking):

  * Django templates
  * **HTMX** for inline updates (no SPA)
  * **Tailwind via CDN** 
* Background jobs 
  * If you want minimal ops: compute consensus on-demand + cache; cron job for leaderboard

## 3.2 Data flow

* User submits forecast → store ForecastRevision → update “latest forecast” pointer → recompute consensus cache for that market.
* When market resolves → compute per-user scores (using snapshot rule) → update leaderboard tables.

---

# 4) Data model (Django models)

Below is a practical schema. Agents can implement exactly this (names are suggestions).

## 4.1 Core tables

### `Market`

* `id` (UUID)
* `title` (str)
* `description` (text, markdown allowed)
* `type` (enum: `BINARY` now; later `CATEGORICAL`, `NUMERIC`)
* `status` (enum: `DRAFT`, `OPEN`, `CLOSED`, `RESOLVED`, `VOID`)
* `created_by` (FK User)
* `created_at`, `updated_at`
* `open_time` (datetime)
* `close_time` (datetime)
* `resolve_time` (datetime, nullable)
* `resolution_source` (text) – how it will be resolved (internal doc link / policy)
* `resolution_notes` (text, nullable)
* `half_life_days` (float, default 30.0)
* `prior_p` (float, default 0.5)
* `prior_weight` (float, default 2.0)
* `p_min` (float default 0.01)
* `p_max` (float default 0.99)
* `freeze_delta_hours` (int default 24)
* `tags` (many-to-many Tag, optional)
* `is_public` (bool; internal-public)
* `restricted_group` (FK Group nullable) (optional)

### `MarketResolution`

* `id`
* `market` (OneToOne Market)
* `outcome` (bool for binary; later FK to Outcome)
* `resolved_by` (FK User)
* `resolved_at` (datetime)
* `evidence_url` (URL nullable)
* `notes` (text nullable)
* `status` (enum: `RESOLVED`, `VOID`)

### `ForecastLatest`

A materialized “latest forecast per user per market” for fast reads (optional but helpful).

* `id`
* `market` (FK)
* `user` (FK)
* `p` (float)
* `updated_at` (datetime)
* `latest_revision` (FK ForecastRevision)
  Unique constraint: `(market, user)`

### `ForecastRevision`

Immutable history.

* `id`
* `market` (FK)
* `user` (FK)
* `p` (float)
* `created_at` (datetime)
* `rationale` (text nullable)
  Indexes:
* `(market, user, created_at)`
* `(market, created_at)`

### `MarketConsensusSnapshot`

Store computed consensus over time (for charting).

* `id`
* `market` (FK)
* `as_of` (datetime)
* `p_consensus` (float)
* `sum_weight` (float)
* `neff` (float)
* `last_activity_at` (datetime nullable)
  Indexes:
* `(market, as_of)`

Policy: write a snapshot on:

* each forecast submission (or throttled to e.g., once per 5 minutes per market)
* and a daily cron for staleness drift (optional; or compute on read)

### `Score`

Stores scoring per market per user once resolved.

* `id`
* `season` (FK Season)
* `market` (FK)
* `user` (FK)
* `snapshot_time` (datetime) (freeze_time used)
* `p_snapshot` (float)
* `outcome` (bool)
* `raw_log_score` (float)  # ln(p) or ln(1-p)
* `scaled_points` (int) nullable  # optional
  Unique constraint: `(market, user)`

### `Season`

* `id`
* `name`
* `start_at`, `end_at`
* `status` (`ACTIVE`, `CLOSED`)
* `min_markets_to_rank` (int default 10)

### `LeaderboardEntry`

Materialized table for fast UI.

* `id`
* `season` (FK)
* `user` (FK)
* `markets_scored` (int)
* `sum_log_score` (float)
* `avg_log_score` (float)
* `rank` (int)
* `updated_at`

## 4.2 Optional tables (nice-to-have)

* `Subscription` (user follows a market)
* `Comment` (discussion per market)
* `AuditLog` (actions: create/resolve/void)
* `PointsWallet` / `Prize` (if you later award points/prizes)

---

# 5) Core algorithms (implementation-ready)

## 5.1 Consensus computation (binary)

Inputs:

* market config: `H`, `p0`, `w0`, clamp `[p_min,p_max]`
* latest forecasts list: `(p_i, t_i)` for i

Steps:

1. Clamp each `p_i` to `[p_min,p_max]`.
2. `w_i = 2^(-Δt_i/H)` where `Δt_i` in days.
3. `l_i = logit(p_i)`
4. `L = (w0*logit(p0) + Σ(w_i*l_i)) / (w0 + Σ(w_i))`
5. `p = sigmoid(L)`
6. compute `sum_weight = Σ w_i`
7. compute `neff = (sum_weight^2) / Σ(w_i^2)` (if sum_weight>0 else 0)

Return: `p, sum_weight, neff, last_activity_at`

Caching:

* store into `MarketConsensusSnapshot` with `as_of=now`.

## 5.2 Freeze snapshot selection

For each resolved market:

* `freeze_time = close_time - freeze_delta_hours`
* For each user:

  * find latest ForecastRevision where `created_at <= freeze_time`
  * if none → user not scored

Efficiency:

* query revisions ordered by created_at desc per user (use indexes)
* or precompute a per-user latest-before-freeze using SQL window functions (agents can choose)

## 5.3 Scoring

Binary log score:

* if outcome is YES: `raw = ln(p_snapshot)`
* else `raw = ln(1 - p_snapshot)`

Scaled points (optional):

* Decide scale once and keep stable across seasons:

  * example: `scaled = round(100 * raw)` gives negative values; OK internally
  * or shift: `scaled = round(100 * raw + 500)` if you want positive numbers
    Store both raw and scaled.

Leaderboard:

* per season:

  * sum and avg across Score rows
  * rank users who have `markets_scored >= min_markets_to_rank`

---

# 6) API design (DRF)

Base: `/api/v1/`

## 6.1 Auth

* Session auth (internal) or JWT (if you want future clients)
* SSO integration optional (later): SAML/OIDC; keep auth pluggable.

## 6.2 Endpoints

### Markets

* `GET /markets?status=OPEN`

  * returns list with current consensus fields (cached)
* `GET /markets/{id}`

  * includes description, resolution source, user’s latest forecast, consensus history (optional)
* `POST /markets/{id}/forecast`

  * body: `{ "p": 0.63, "rationale": "..." }`
  * writes ForecastRevision + updates ForecastLatest + recompute consensus snapshot
* `GET /markets/{id}/revisions?me=1`

  * user’s history for that market

### Consensus

* `GET /markets/{id}/consensus`

  * returns latest snapshot + freshness stats

### Leaderboard

* `GET /seasons/active`
* `GET /seasons/{id}/leaderboard`

  * returns ranked entries + stats
* `GET /users/me/performance`

  * per-market scores, calibration stats (optional later)

### Moderation

* `POST /markets` (moderator)
* `PATCH /markets/{id}` (moderator)
* `POST /markets/{id}/close` (moderator)
* `POST /markets/{id}/resolve`

  * body: `{ "outcome": true, "evidence_url": "...", "notes": "..." }`
  * triggers scoring job + leaderboard recompute
* `POST /markets/{id}/void`

---

# 7) Frontend (simple, decent-looking, minimal JS)

## 7.1 Recommendation: Django templates + HTMX + Tailwind CDN

Why:

* Fast to ship
* “Modern enough” UI
* HTMX gives interactive updates without React/Vue complexity

### Pages

1. **Home / Markets list**

   * tabs: Open / Closing soon / Closed / Resolved
   * each card shows:

     * title
     * consensus probability (big)
     * freshness: last activity, Neff badge
     * close date
     * “Forecast” button

2. **Market detail**

   * title + full resolution criteria
   * big consensus probability
   * freshness panel: Neff, median age, last activity
   * your current forecast + update form:

     * slider 1–99% + numeric input
     * optional rationale textbox
     * submit via HTMX, update consensus panel without full refresh
   * (Optional) small line chart of consensus over time (Chart.js)

3. **Leaderboard**

   * season selector (active by default)
   * table: rank, name, avg score, markets scored
   * your position highlighted

4. **My performance**

   * list of scored markets and your forecasts
   * (Optional) calibration plot later

## 7.2 UI cues to handle “stale consensus”

Make staleness visible:

* if `Neff < 5` show “Low confidence” badge
* show “last update: X days ago”
* show “fresh forecasters: ~Neff”

---

# 8) Moderation and quality control (critical to success)

## 8.1 Market creation template (enforced fields)

Moderators must provide:

* One-sentence title
* Full resolution rule (objective)
* Close time, resolve-by time
* Evidence source(s)
* Tags
* Half-life bucket (7/30/90) default

## 8.2 Disputes

MVP:

* “Resolution is final by moderator group”
* Store evidence URL + notes
  Later:
* add dispute window + vote/appeal

## 8.3 Avoid bad questions

Disallow / warn:

* ambiguous wording
* “self-fulfilling” questions where participants can cause the outcome
* questions without credible resolution source

---

# 9) Ops, performance, and jobs

At your scale, you can start simple:

* Recompute consensus snapshot on every forecast write.
* Recompute leaderboard on market resolution.

Optional jobs:

* nightly job to “refresh” consensus snapshots (to show drift toward prior even without new forecasts)
* weekly job to close ended seasons and open new season

---

# 10) Testing plan

## Unit tests

* consensus computation:

  * matches expected for symmetric inputs
  * decays toward prior as Δt increases
  * Neff computed correctly
* freeze snapshot selection:

  * chooses correct revision
  * handles none-before-freeze
* scoring:

  * correct log score for outcomes
  * clamps probabilities

## Integration tests

* market open → forecast submission → consensus update visible
* close → disallow new forecasts
* resolve → scores generated → leaderboard updated

## Security tests

* permissions (user can’t resolve)
* restricted markets visible only to group

---

# 11) Deployment (minimal viable)

* Docker compose: `web` (Django)
* Env vars for secrets
* Run behind internal reverse proxy (nginx/Traefik)
* Backups: daily copy

---

# 12) Implementation milestones (task breakdown for agents)

## Milestone A — MVP skeleton (1–2 days)

* Django project + db 
* Auth (basic)
* Models + migrations for Market, ForecastRevision, ForecastLatest, Resolution, Season, Score
* Admin site for moderators

**Acceptance:** can create/open market in admin; users can log in.

## Milestone B — Forecast submission + consensus (2–4 days)

* Forecast submission endpoint + form
* Consensus computation module + caching
* Market list + market detail pages with consensus + “my forecast”

**Acceptance:** submitting forecast updates consensus and shows freshness stats.

## Milestone C — Resolution + scoring + leaderboard (2–4 days)

* Resolve endpoint/admin action
* Snapshot selection + score computation
* Season + leaderboard materialization
* Leaderboard page

**Acceptance:** resolve a market produces Score rows and updates leaderboard ranks.

## Milestone D — UX polish + guardrails (2–5 days)

* Tailwind styling
* HTMX inline updates
* Staleness indicators + sorting “needs attention”
* Rate limits for spam (optional)
* Audit log (optional)

**Acceptance:** usable, decent-looking internal app.

## Milestone E — Extensions (as needed)

* Multi-outcome questions (categorical distributions)
* Per-market subscriptions + targeted notifications
* Two-checkpoint scoring
* Team-restricted markets
* Slack bot integration

---

# 13) Defaults (so agents don’t need more product decisions)

Set these as settings (editable in admin later):

* `p_min=0.01`, `p_max=0.99`
* `prior_p=0.5`, `prior_weight=2.0`
* `half_life_days`:

  * default 30
  * moderator can set 7/30/90
* `freeze_delta_hours=24`
* `season_length_days=90` (quarterly) or 30 (monthly)
* `min_markets_to_rank=10`

