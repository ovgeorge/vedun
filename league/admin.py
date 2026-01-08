from datetime import time

from django import forms
from django.contrib import admin

from league.models import (
    ForecastLatest,
    ForecastRevision,
    LeaderboardEntry,
    Market,
    MarketConsensusSnapshot,
    MarketResolution,
    Score,
    Season,
    Tag,
)


@admin.register(Tag)
class TagAdmin(admin.ModelAdmin):
    search_fields = ["name"]


class ForecastRevisionInline(admin.TabularInline):
    model = ForecastRevision
    extra = 0
    readonly_fields = ["user", "p", "created_at", "rationale"]
    can_delete = False


class ForecastLatestInline(admin.TabularInline):
    model = ForecastLatest
    extra = 0
    readonly_fields = ["user", "p", "updated_at", "latest_revision"]
    can_delete = False


class MarketConsensusSnapshotInline(admin.TabularInline):
    model = MarketConsensusSnapshot
    extra = 0
    readonly_fields = ["as_of", "p_consensus", "sum_weight", "neff", "last_activity_at"]
    can_delete = False


@admin.register(Market)
class MarketAdmin(admin.ModelAdmin):
    class MarketAdminForm(forms.ModelForm):
        class Meta:
            model = Market
            fields = "__all__"

        def clean_close_time(self):
            value = self.cleaned_data.get("close_time")
            if value and value.time() == time(0, 0):
                return value.replace(hour=23, minute=59, second=0, microsecond=0)
            return value

    form = MarketAdminForm
    list_display = ["title", "status", "open_time", "close_time", "created_by"]
    list_filter = ["status", "type", "is_public", "restricted_group", "tags"]
    search_fields = ["title"]
    autocomplete_fields = ["created_by", "restricted_group", "tags"]
    inlines = [ForecastLatestInline, ForecastRevisionInline, MarketConsensusSnapshotInline]

    def save_model(self, request, obj, form, change):
        if not change and not obj.created_by_id:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(MarketResolution)
class MarketResolutionAdmin(admin.ModelAdmin):
    list_display = ["market", "status", "outcome", "resolved_by", "resolved_at"]
    list_filter = ["status", "outcome"]
    search_fields = ["market__title"]


@admin.register(Season)
class SeasonAdmin(admin.ModelAdmin):
    list_display = ["name", "status", "start_at", "end_at", "min_markets_to_rank"]
    list_filter = ["status"]
    search_fields = ["name"]


@admin.register(Score)
class ScoreAdmin(admin.ModelAdmin):
    list_display = ["season", "market", "user", "raw_log_score", "scaled_points"]
    list_filter = ["season"]
    search_fields = ["market__title", "user__email", "user__display_name"]
    autocomplete_fields = ["season", "market", "user"]


@admin.register(LeaderboardEntry)
class LeaderboardEntryAdmin(admin.ModelAdmin):
    list_display = ["season", "rank", "user", "avg_log_score", "markets_scored"]
    list_filter = ["season"]
    search_fields = ["user__email", "user__display_name"]
    autocomplete_fields = ["season", "user"]
