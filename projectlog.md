# Project log — Vedun forecasting league

This log is intentionally more detailed than the git commit messages. It explains *what* was built, *why* choices were made, and where to look in the code.

## 2026-01-08 — Initial implementation

### Commit `3a7ee15` — Scaffold Django project (uv + settings)

**What**
- Created a new Django project and configured dependency management via **uv**.
- Added baseline Django settings for a small internal deployment (sqlite, session auth) and enabled DRF/HTMX support.

**Why**
- The `project.md` spec calls for **Django + sqlite** with a simple server-rendered UI and **DRF** for APIs.
- Using **uv** (`pyproject.toml` + `uv.lock`) keeps dependency resolution fast, reproducible, and aligned with the repo guidance to prefer libraries and tooling over hand-rolled setups.

**Where**
- Dependency management: `pyproject.toml`, `uv.lock`
- Django project entrypoints: `manage.py`, `vedun/settings.py`, `vedun/urls.py`
- Ignore dev artifacts (venv, caches, sqlite db): `.gitignore`

### Commit `db0f7c0` — Markets UI/API and moderation

**What**
- Implemented the core app (`league`) with:
  - The **data model** from `project.md` (Markets, Forecasts, Consensus snapshots, Seasons, Scores, Leaderboard entries).
  - **Consensus computation** with staleness decay in log-odds space.
  - **Forecast submission** (HTML + HTMX) and **DRF API** endpoints.
  - A simple, modern UI with **Django templates + Tailwind CDN** and inline updates via **HTMX**.
  - Moderator actions (close, resolve, void) and admin registrations for managing data.

**Why**
- The spec’s two “core requirements” are:
  1) A staleness-resistant consensus (decays toward a prior without users re-submitting), and
  2) A top-10 leaderboard based on a proper scoring rule on resolved markets.
- The implementation leans on mature libraries:
  - DRF for a clean API layer
  - django-htmx for low-friction interactive UI patterns
  - markdown + bleach for safe markdown rendering in descriptions

**Where**
- Models (schema from `project.md`): `league/models.py`
  - `Market`, `ForecastRevision`, `ForecastLatest`, `MarketConsensusSnapshot`
  - `Season`, `Score`, `LeaderboardEntry`
  - `MarketResolution`, `Tag`
- Core logic (consensus/scoring/leaderboard):
  - `league/services.py`
    - `compute_consensus(...)`: logit/sigmoid aggregation with recency weights and `Neff`
    - `record_forecast(...)`: writes immutable revision + updates latest + stores a snapshot
    - `score_market(...)`: freeze snapshot rule (`close_time - freeze_delta_hours`) + log score
    - `recompute_leaderboard(...)`: materializes leaderboard entries and ranks eligible users
- Web pages:
  - Routing: `league/urls.py`, `vedun/urls.py`
  - Views: `league/views.py`
  - Templates:
    - Base/layout + login: `templates/base.html`, `templates/registration/login.html`
    - Markets list/detail: `league/templates/league/market_list.html`, `league/templates/league/market_detail.html`
    - HTMX partial for consensus+forecast panel: `league/templates/league/_market_dynamic.html`
    - Leaderboard / My performance: `league/templates/league/leaderboard.html`, `league/templates/league/my_performance.html`
- API:
  - Serializers: `league/api/serializers.py`
  - Viewsets/actions: `league/api/views.py`
  - URLs: `league/api/urls.py`
- Moderation/permissions:
  - Moderator check + DRF permission: `league/permissions.py` (group name: `Moderators`, staff/superuser also allowed)
  - Admin UI registrations: `league/admin.py`

**Notable product behaviors implemented**
- **Consensus** uses time-decayed weights: older forecasts contribute less, and as all weights decay the consensus drifts toward `prior_p` (see `league/services.py:compute_consensus`).
- **Forecasting UI** is quick and low-friction (slider + optional rationale) and updates the displayed consensus via HTMX without a full page reload (see `league/templates/league/_market_dynamic.html` and `league/views.py:market_forecast`).
- **Scoring** uses the log score with a clamp via `p_min/p_max`, and uses the **freeze snapshot** rule (see `league/services.py:score_market`).
- **Leaderboard** is materialized in `LeaderboardEntry` for fast reads, and recomputed on market resolution (see `league/services.py:recompute_leaderboard`).

### Commit `8ab94b6` — Migrations and unit tests

**What**
- Added the initial migration for the entire schema.
- Added focused unit tests for consensus, decay behavior, freeze snapshot selection, log-score clamping, and forecast bounds validation.

**Why**
- The spec includes a concrete testing plan; these tests target the non-trivial parts where regressions are most likely (math + time logic).

**Where**
- Migration: `league/migrations/0001_initial.py`
- Tests: `league/tests.py`

### Commit `ab48d3b` — Translate UI to Russian

**What**
- Translated all user-facing pages and messages to **Russian-only** (no language selection).
- Switched Django’s default locale to Russian and restricted available languages to `ru`.
- Updated status/type display labels to Russian so the “status pills” read naturally.

**Why**
- The product is currently intended for Russian-speaking internal users; Russian-only avoids ambiguity and eliminates the need for language switching logic at this stage.
- Setting the locale at the framework level ensures built-in bits (e.g., `timesince`, admin chrome) use Russian translations consistently.

**Where**
- Locale defaults: `vedun/settings.py` (`LANGUAGE_CODE="ru"`, `LANGUAGES=[("ru","Русский")]`, `LocaleMiddleware`)
- Templates (translated text): `templates/base.html`, `templates/registration/login.html`, `league/templates/league/*`
- User-visible flash messages + form validation text: `league/views.py`, `league/services.py`, `league/forms.py`
- API error strings (kept consistent with Russian-only deployment): `league/api/views.py`
- Choice labels migration (non-DB behavior, keeps migration state consistent): `league/migrations/0002_alter_market_status_alter_market_type_and_more.py`

### Commit `b6d1243` — Add email OTP login and user profiles

**What**
- Added a custom user model with `email` as the login identifier and `display_name` as the primary UI name.
- Implemented **email OTP login** (4 digits, TTL 30 minutes) suitable for an internal “admin-provisioned users” setup.
- Added a **Profile** page so users can self-edit `display_name` and basic info.
- Updated leaderboard and API “user display” fields to use `display_name` (so emails can stay out of the UI).

**Why**
- The org has no SSO, and admins provision access by maintaining a user list; OTP-by-email via SMTP is the lowest-friction setup.
- Switching to a custom user model now avoids painful migrations later and enables a clean separation between “login identifier” (email) and “public UI name” (`display_name`).

**Where**
- Custom user + OTP storage: `accounts/models.py` (`User`, `EmailOTP`)
- OTP issuance/verification + email sending: `accounts/services.py`
- Login and profile views: `accounts/views.py`, `accounts/urls.py`
- Login/profile templates: `templates/accounts/login.html`, `templates/accounts/profile.html`
- Settings (custom user + email backend + OTP config): `vedun/settings.py`
- Routing: `vedun/urls.py`
- Display name usage in UI/API: `templates/base.html`, `league/templates/league/leaderboard.html`, `league/api/serializers.py`
- Tests for OTP + updated league tests for custom user: `accounts/tests.py`, `league/tests.py`

## How to run locally

1) Install deps: `uv sync`
2) Migrate DB: `uv run python manage.py migrate`
3) Create an admin user: `uv run python manage.py createsuperuser` (asks for email + display name)
4) Start server: `uv run python manage.py runserver`

Then:
- Visit `http://127.0.0.1:8000/login/`
- In dev (`DEBUG=1`) OTP emails go to the console by default; set SMTP env vars in `vedun/settings.py` to send real mail.
- Admin at `http://127.0.0.1:8000/admin/` (create users by email + display name)

## Notes / follow-ups (optional)

- **Consensus snapshots** are written on forecast submissions; drift-without-new-forecasts can be added later via a scheduled job if desired (see `project.md` §9).
- **Seasons** are created lazily (monthly) when needed; season rotation/closure can be automated later via a management command or cron.
