import uuid

from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import Group
from django.db import models
from django.utils import timezone


def default_close_time():
    now = timezone.now()
    return now.replace(hour=23, minute=59, second=0, microsecond=0)


class MarketType(models.TextChoices):
    BINARY = "BINARY", "Бинарный"
    CATEGORICAL = "CATEGORICAL", "Категориальный"
    NUMERIC = "NUMERIC", "Числовой"


class MarketStatus(models.TextChoices):
    DRAFT = "DRAFT", "Черновик"
    OPEN = "OPEN", "Открыт"
    CLOSED = "CLOSED", "Закрыт"
    RESOLVED = "RESOLVED", "Разрешён"
    VOID = "VOID", "Аннулирован"


class ResolutionStatus(models.TextChoices):
    RESOLVED = "RESOLVED", "Разрешён"
    VOID = "VOID", "Аннулирован"


class SeasonStatus(models.TextChoices):
    ACTIVE = "ACTIVE", "Активный"
    CLOSED = "CLOSED", "Закрыт"


class Tag(models.Model):
    name = models.CharField(max_length=64, unique=True)

    def __str__(self) -> str:
        return self.name


class Market(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)

    type = models.CharField(max_length=16, choices=MarketType.choices, default=MarketType.BINARY)
    status = models.CharField(max_length=16, choices=MarketStatus.choices, default=MarketStatus.DRAFT)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="markets_created"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    open_time = models.DateTimeField(default=timezone.now)
    close_time = models.DateTimeField(default=default_close_time)
    resolve_time = models.DateTimeField(null=True, blank=True)

    resolution_source = models.TextField(blank=True)
    resolution_notes = models.TextField(blank=True)

    half_life_days = models.FloatField(default=30.0)
    prior_p = models.FloatField(default=0.5)
    prior_weight = models.FloatField(default=2.0)
    p_min = models.FloatField(default=0.01)
    p_max = models.FloatField(default=0.99)
    freeze_delta_hours = models.IntegerField(default=24)

    tags = models.ManyToManyField(Tag, blank=True, related_name="markets")
    is_public = models.BooleanField(default=False)
    restricted_group = models.ForeignKey(
        Group, on_delete=models.SET_NULL, null=True, blank=True, related_name="restricted_markets"
    )

    class Meta:
        indexes = [
            models.Index(fields=["status", "close_time"]),
            models.Index(fields=["open_time", "close_time"]),
        ]

    def __str__(self) -> str:
        return self.title

    def freeze_time(self):
        return self.close_time - timedelta(hours=self.freeze_delta_hours)

    def effective_status(self, now=None) -> str:
        now = now or timezone.now()

        if self.status in {MarketStatus.RESOLVED, MarketStatus.VOID}:
            return self.status
        if self.status == MarketStatus.CLOSED:
            return MarketStatus.CLOSED
        if now < self.open_time:
            return MarketStatus.DRAFT
        if now >= self.close_time:
            return MarketStatus.CLOSED
        return MarketStatus.OPEN

    def effective_status_label(self, now=None) -> str:
        return MarketStatus(self.effective_status(now=now)).label

    def is_open_for_forecasting(self, now=None) -> bool:
        now = now or timezone.now()
        return self.effective_status(now=now) == MarketStatus.OPEN

    def can_view(self, user) -> bool:
        if user.is_staff or user.is_superuser:
            return True
        if not self.is_public and self.restricted_group_id is None:
            return False
        if self.restricted_group_id is None:
            return True
        return user.groups.filter(id=self.restricted_group_id).exists()


class MarketResolution(models.Model):
    market = models.OneToOneField(Market, on_delete=models.CASCADE, related_name="resolution")
    outcome = models.BooleanField(null=True, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="resolutions_made"
    )
    resolved_at = models.DateTimeField(default=timezone.now)
    evidence_url = models.URLField(blank=True)
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=16, choices=ResolutionStatus.choices, default=ResolutionStatus.RESOLVED)

    def __str__(self) -> str:
        return f"{self.market_id} ({self.status})"


class ForecastRevision(models.Model):
    market = models.ForeignKey(Market, on_delete=models.CASCADE, related_name="forecast_revisions")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="forecast_revisions"
    )
    p = models.FloatField()
    created_at = models.DateTimeField(auto_now_add=True)
    rationale = models.TextField(blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["market", "user", "created_at"]),
            models.Index(fields=["market", "created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.market_id} {self.user_id} p={self.p:.3f}"


class ForecastLatest(models.Model):
    market = models.ForeignKey(Market, on_delete=models.CASCADE, related_name="forecast_latests")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="forecast_latests"
    )
    p = models.FloatField()
    updated_at = models.DateTimeField()
    latest_revision = models.ForeignKey(
        ForecastRevision, on_delete=models.PROTECT, related_name="as_latest_for"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["market", "user"], name="uniq_latest_per_market_user")
        ]
        indexes = [
            models.Index(fields=["market", "updated_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.market_id} {self.user_id} p={self.p:.3f}"


class MarketConsensusSnapshot(models.Model):
    market = models.ForeignKey(Market, on_delete=models.CASCADE, related_name="consensus_snapshots")
    as_of = models.DateTimeField(default=timezone.now)
    p_consensus = models.FloatField()
    sum_weight = models.FloatField()
    neff = models.FloatField()
    last_activity_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=["market", "as_of"]),
        ]

    def __str__(self) -> str:
        return f"{self.market_id} @ {self.as_of:%Y-%m-%d %H:%M} p={self.p_consensus:.3f}"


class Season(models.Model):
    name = models.CharField(max_length=128, unique=True)
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    status = models.CharField(max_length=16, choices=SeasonStatus.choices, default=SeasonStatus.ACTIVE)
    min_markets_to_rank = models.IntegerField(default=10)

    class Meta:
        indexes = [
            models.Index(fields=["status", "start_at", "end_at"]),
        ]

    def __str__(self) -> str:
        return self.name


class Score(models.Model):
    season = models.ForeignKey(Season, on_delete=models.PROTECT, related_name="scores")
    market = models.ForeignKey(Market, on_delete=models.PROTECT, related_name="scores")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="scores")
    snapshot_time = models.DateTimeField()
    p_snapshot = models.FloatField()
    outcome = models.BooleanField()
    raw_log_score = models.FloatField()
    scaled_points = models.IntegerField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["market", "user"], name="uniq_score_per_market_user")]
        indexes = [
            models.Index(fields=["season", "user"]),
            models.Index(fields=["season", "raw_log_score"]),
        ]

    def __str__(self) -> str:
        return f"{self.season_id} {self.market_id} {self.user_id} {self.raw_log_score:.3f}"


class LeaderboardEntry(models.Model):
    season = models.ForeignKey(Season, on_delete=models.PROTECT, related_name="leaderboard_entries")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="leaderboard_entries"
    )
    markets_scored = models.IntegerField()
    sum_log_score = models.FloatField()
    avg_log_score = models.FloatField()
    rank = models.IntegerField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["season", "user"], name="uniq_leaderboard_entry_per_season_user")
        ]
        indexes = [
            models.Index(fields=["season", "rank"]),
        ]

    def __str__(self) -> str:
        return f"{self.season_id} {self.user_id} rank={self.rank}"
