from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime
from statistics import median
from typing import Iterable

import bleach
import markdown
from django.db import transaction
from django.db.models import Avg, Count, Sum
from django.utils import timezone

from league.models import (
    ForecastLatest,
    ForecastRevision,
    LeaderboardEntry,
    Market,
    MarketConsensusSnapshot,
    MarketResolution,
    MarketStatus,
    ResolutionStatus,
    Score,
    Season,
    SeasonStatus,
)


class DomainError(Exception):
    pass


@dataclass(frozen=True)
class ConsensusResult:
    p_consensus: float
    sum_weight: float
    neff: float
    last_activity_at: datetime | None
    median_age_days: float | None


def clamp_probability(p: float, *, p_min: float, p_max: float) -> float:
    return min(p_max, max(p_min, p))


def logit(p: float) -> float:
    return math.log(p / (1.0 - p))


def sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


def compute_consensus(
    *,
    market: Market,
    latest_forecasts: Iterable[ForecastLatest],
    now: datetime,
) -> ConsensusResult:
    p0 = clamp_probability(market.prior_p, p_min=market.p_min, p_max=market.p_max)
    w0 = float(market.prior_weight)
    half_life_days = float(market.half_life_days) if market.half_life_days else 0.0

    denom = w0
    total = w0 * logit(p0)

    sum_weight = 0.0
    sum_weight_sq = 0.0
    last_activity_at: datetime | None = None
    ages_days: list[float] = []

    for latest in latest_forecasts:
        p_i = clamp_probability(latest.p, p_min=market.p_min, p_max=market.p_max)
        age_days = max(0.0, (now - latest.updated_at).total_seconds() / 86_400.0)
        ages_days.append(age_days)

        if half_life_days <= 0:
            w_i = 1.0
        else:
            w_i = 2.0 ** (-age_days / half_life_days)

        denom += w_i
        total += w_i * logit(p_i)
        sum_weight += w_i
        sum_weight_sq += w_i * w_i

        if last_activity_at is None or latest.updated_at > last_activity_at:
            last_activity_at = latest.updated_at

    p_consensus = sigmoid(total / denom) if denom > 0 else p0
    neff = (sum_weight * sum_weight / sum_weight_sq) if sum_weight_sq > 0 else 0.0
    median_age_days = median(ages_days) if ages_days else None

    return ConsensusResult(
        p_consensus=p_consensus,
        sum_weight=sum_weight,
        neff=neff,
        last_activity_at=last_activity_at,
        median_age_days=median_age_days,
    )


def compute_consensus_for_market(*, market: Market, now: datetime | None = None) -> ConsensusResult:
    now = now or timezone.now()
    latest = ForecastLatest.objects.filter(market=market).only("p", "updated_at")
    return compute_consensus(market=market, latest_forecasts=latest, now=now)


def create_consensus_snapshot(*, market: Market, now: datetime | None = None) -> MarketConsensusSnapshot:
    now = now or timezone.now()
    consensus = compute_consensus_for_market(market=market, now=now)
    return MarketConsensusSnapshot.objects.create(
        market=market,
        as_of=now,
        p_consensus=consensus.p_consensus,
        sum_weight=consensus.sum_weight,
        neff=consensus.neff,
        last_activity_at=consensus.last_activity_at,
    )


def record_forecast(
    *,
    market: Market,
    user,
    p: float,
    rationale: str = "",
    now: datetime | None = None,
) -> tuple[ForecastRevision, MarketConsensusSnapshot]:
    now = now or timezone.now()

    if not market.is_open_for_forecasting(now=now):
        raise DomainError("Вопрос сейчас не открыт для прогнозов.")

    if not (market.p_min <= p <= market.p_max):
        raise DomainError(
            f"Вероятность должна быть между {market.p_min:.2f} и {market.p_max:.2f}."
        )

    with transaction.atomic():
        revision = ForecastRevision.objects.create(market=market, user=user, p=float(p), rationale=rationale)
        ForecastLatest.objects.update_or_create(
            market=market,
            user=user,
            defaults={"p": revision.p, "updated_at": revision.created_at, "latest_revision": revision},
        )
        snapshot = create_consensus_snapshot(market=market, now=now)

    return revision, snapshot


def get_or_create_active_season(*, now: datetime | None = None) -> Season:
    now = now or timezone.now()
    season = (
        Season.objects.filter(status=SeasonStatus.ACTIVE, start_at__lte=now, end_at__gt=now)
        .order_by("-start_at")
        .first()
    )
    if season:
        return season

    start_at = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if start_at.month == 12:
        end_at = start_at.replace(year=start_at.year + 1, month=1)
    else:
        end_at = start_at.replace(month=start_at.month + 1)
    name = start_at.strftime("%Y-%m")

    season, _ = Season.objects.get_or_create(
        name=name,
        defaults={
            "start_at": start_at,
            "end_at": end_at,
            "status": SeasonStatus.ACTIVE,
            "min_markets_to_rank": 10,
        },
    )
    return season


def compute_log_score(*, p_snapshot: float, outcome: bool, market: Market) -> tuple[float, int]:
    p = clamp_probability(p_snapshot, p_min=market.p_min, p_max=market.p_max)
    raw = math.log(p) if outcome else math.log(1.0 - p)
    scaled = round(100 * raw)
    return raw, scaled


def score_market(*, market: Market, season: Season, outcome: bool) -> int:
    freeze_time = market.freeze_time()
    user_ids = (
        ForecastRevision.objects.filter(market=market, created_at__lte=freeze_time)
        .values_list("user_id", flat=True)
        .distinct()
    )

    scores: list[Score] = []
    for user_id in user_ids:
        revision = (
            ForecastRevision.objects.filter(market=market, user_id=user_id, created_at__lte=freeze_time)
            .order_by("-created_at")
            .first()
        )
        if not revision:
            continue
        raw, scaled = compute_log_score(p_snapshot=revision.p, outcome=outcome, market=market)
        scores.append(
            Score(
                season=season,
                market=market,
                user_id=user_id,
                snapshot_time=freeze_time,
                p_snapshot=revision.p,
                outcome=outcome,
                raw_log_score=raw,
                scaled_points=scaled,
            )
        )

    if not scores:
        return 0

    created = Score.objects.bulk_create(scores, ignore_conflicts=True)
    return len(created)


def recompute_leaderboard(*, season: Season) -> int:
    aggregates = (
        Score.objects.filter(season=season)
        .values("user_id")
        .annotate(
            markets_scored=Count("id"),
            sum_log_score=Sum("raw_log_score"),
            avg_log_score=Avg("raw_log_score"),
        )
    )

    entries: list[LeaderboardEntry] = []
    eligible: list[LeaderboardEntry] = []
    for row in aggregates:
        entry = LeaderboardEntry(
            season=season,
            user_id=row["user_id"],
            markets_scored=row["markets_scored"] or 0,
            sum_log_score=row["sum_log_score"] or 0.0,
            avg_log_score=row["avg_log_score"] or 0.0,
            rank=None,
        )
        entries.append(entry)
        if entry.markets_scored >= season.min_markets_to_rank:
            eligible.append(entry)

    eligible.sort(key=lambda e: (e.avg_log_score, e.markets_scored), reverse=True)
    for idx, entry in enumerate(eligible, start=1):
        entry.rank = idx

    with transaction.atomic():
        LeaderboardEntry.objects.filter(season=season).delete()
        LeaderboardEntry.objects.bulk_create(entries)

    return len(entries)


def close_market(*, market: Market, now: datetime | None = None) -> None:
    now = now or timezone.now()
    market.close_time = min(market.close_time, now)
    market.status = MarketStatus.CLOSED
    market.save(update_fields=["close_time", "status", "updated_at"])


def resolve_market(
    *,
    market: Market,
    resolved_by,
    outcome: bool,
    evidence_url: str = "",
    notes: str = "",
    now: datetime | None = None,
) -> MarketResolution:
    now = now or timezone.now()

    try:
        _ = market.resolution
    except MarketResolution.DoesNotExist:
        pass
    else:
        raise DomainError("Вопрос уже был разрешён или аннулирован.")

    if market.status != MarketStatus.CLOSED and now < market.close_time:
        raise DomainError("Чтобы разрешить вопрос, его нужно сначала закрыть.")

    season = get_or_create_active_season(now=now)

    with transaction.atomic():
        market.status = MarketStatus.RESOLVED
        market.resolve_time = now
        market.save(update_fields=["status", "resolve_time", "updated_at"])
        resolution = MarketResolution.objects.create(
            market=market,
            outcome=bool(outcome),
            resolved_by=resolved_by,
            resolved_at=now,
            evidence_url=evidence_url,
            notes=notes,
            status=ResolutionStatus.RESOLVED,
        )
        score_market(market=market, season=season, outcome=bool(outcome))
        recompute_leaderboard(season=season)

    return resolution


def void_market(
    *,
    market: Market,
    voided_by,
    evidence_url: str = "",
    notes: str = "",
    now: datetime | None = None,
) -> MarketResolution:
    now = now or timezone.now()

    try:
        _ = market.resolution
    except MarketResolution.DoesNotExist:
        pass
    else:
        raise DomainError("Вопрос уже был разрешён или аннулирован.")

    with transaction.atomic():
        market.status = MarketStatus.VOID
        market.resolve_time = now
        market.save(update_fields=["status", "resolve_time", "updated_at"])
        resolution = MarketResolution.objects.create(
            market=market,
            outcome=None,
            resolved_by=voided_by,
            resolved_at=now,
            evidence_url=evidence_url,
            notes=notes,
            status=ResolutionStatus.VOID,
        )

    return resolution


_MARKDOWN_ALLOWED_TAGS = set(bleach.sanitizer.ALLOWED_TAGS).union(
    {
        "p",
        "br",
        "pre",
        "code",
        "hr",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "blockquote",
        "ul",
        "ol",
        "li",
    }
)
_MARKDOWN_ALLOWED_ATTRS = dict(bleach.sanitizer.ALLOWED_ATTRIBUTES)
_MARKDOWN_ALLOWED_ATTRS["a"] = ["href", "title", "rel", "target"]


def render_markdown_safe(text: str) -> str:
    html = markdown.markdown(text or "", extensions=["fenced_code", "tables"])
    cleaned = bleach.clean(html, tags=_MARKDOWN_ALLOWED_TAGS, attributes=_MARKDOWN_ALLOWED_ATTRS, strip=True)
    return bleach.linkify(cleaned)
