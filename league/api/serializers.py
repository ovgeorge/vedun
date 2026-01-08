from __future__ import annotations

from django.utils import timezone
from rest_framework import serializers

from league.models import (
    ForecastRevision,
    LeaderboardEntry,
    Market,
    Score,
    Season,
    Tag,
)
from league.services import compute_consensus


class TagSerializer(serializers.ModelSerializer):
    class Meta:
        model = Tag
        fields = ["name"]


class MarketWriteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Market
        fields = [
            "id",
            "title",
            "description",
            "type",
            "status",
            "open_time",
            "close_time",
            "resolution_source",
            "resolution_notes",
            "half_life_days",
            "prior_p",
            "prior_weight",
            "p_min",
            "p_max",
            "freeze_delta_hours",
            "is_public",
            "restricted_group",
            "tags",
        ]
        read_only_fields = ["id"]


class MarketReadSerializer(serializers.ModelSerializer):
    tags = TagSerializer(many=True, read_only=True)
    effective_status = serializers.SerializerMethodField()
    consensus = serializers.SerializerMethodField()
    my_latest = serializers.SerializerMethodField()

    class Meta:
        model = Market
        fields = [
            "id",
            "title",
            "description",
            "type",
            "status",
            "effective_status",
            "created_at",
            "updated_at",
            "open_time",
            "close_time",
            "resolve_time",
            "resolution_source",
            "resolution_notes",
            "half_life_days",
            "prior_p",
            "prior_weight",
            "p_min",
            "p_max",
            "freeze_delta_hours",
            "tags",
            "is_public",
            "restricted_group",
            "consensus",
            "my_latest",
        ]

    def get_effective_status(self, obj: Market) -> str:
        return obj.effective_status(now=timezone.now())

    def get_consensus(self, obj: Market) -> dict:
        now = timezone.now()
        latest = list(obj.forecast_latests.all())
        consensus = compute_consensus(market=obj, latest_forecasts=latest, now=now)
        return {
            "p_consensus": consensus.p_consensus,
            "sum_weight": consensus.sum_weight,
            "neff": consensus.neff,
            "last_activity_at": consensus.last_activity_at,
            "median_age_days": consensus.median_age_days,
            "as_of": now,
        }

    def get_my_latest(self, obj: Market) -> dict | None:
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if not user or not user.is_authenticated:
            return None
        for latest in obj.forecast_latests.all():
            if latest.user_id == user.id:
                return {"p": latest.p, "updated_at": latest.updated_at}
        return None


class ForecastRevisionSerializer(serializers.ModelSerializer):
    class Meta:
        model = ForecastRevision
        fields = ["id", "market", "user", "p", "created_at", "rationale"]


class SeasonSerializer(serializers.ModelSerializer):
    class Meta:
        model = Season
        fields = ["id", "name", "start_at", "end_at", "status", "min_markets_to_rank"]


class LeaderboardEntrySerializer(serializers.ModelSerializer):
    user_display = serializers.SerializerMethodField()

    class Meta:
        model = LeaderboardEntry
        fields = ["rank", "user", "user_display", "markets_scored", "sum_log_score", "avg_log_score", "updated_at"]

    def get_user_display(self, obj: LeaderboardEntry) -> str:
        return getattr(obj.user, "get_full_name", lambda: "")() or obj.user.get_username()


class ScoreSerializer(serializers.ModelSerializer):
    market_title = serializers.CharField(source="market.title", read_only=True)

    class Meta:
        model = Score
        fields = [
            "id",
            "season",
            "market",
            "market_title",
            "snapshot_time",
            "p_snapshot",
            "outcome",
            "raw_log_score",
            "scaled_points",
        ]
