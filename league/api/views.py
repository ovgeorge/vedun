from __future__ import annotations

from django.db.models import Q
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from league.api.serializers import (
    ForecastRevisionSerializer,
    LeaderboardEntrySerializer,
    MarketReadSerializer,
    MarketWriteSerializer,
    ScoreSerializer,
    SeasonSerializer,
)
from league.models import ForecastRevision, LeaderboardEntry, Market, MarketStatus, Score, Season
from league.permissions import IsModerator, is_moderator
from league.services import (
    DomainError,
    close_market,
    compute_consensus_for_market,
    get_or_create_active_season,
    record_forecast,
    recompute_leaderboard,
    resolve_market,
    void_market,
)


class MarketViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated]

    def get_permissions(self):
        if self.action in {"create", "update", "partial_update", "destroy"}:
            return [IsModerator()]
        return super().get_permissions()

    def get_queryset(self):
        user = self.request.user
        qs = (
            Market.objects.select_related("created_by", "restricted_group")
            .prefetch_related("forecast_latests", "tags")
            .all()
        )
        if not (user.is_staff or user.is_superuser):
            qs = qs.filter(
                Q(restricted_group__isnull=True, is_public=True) | Q(restricted_group__in=user.groups.all())
            )

        status_filter = self.request.query_params.get("status")
        if status_filter:
            now = timezone.now()
            status_filter = status_filter.upper()
            if status_filter == MarketStatus.OPEN:
                qs = qs.exclude(status__in=[MarketStatus.RESOLVED, MarketStatus.VOID, MarketStatus.CLOSED]).filter(
                    open_time__lte=now, close_time__gt=now
                )
            elif status_filter == MarketStatus.CLOSED:
                qs = qs.exclude(status__in=[MarketStatus.RESOLVED, MarketStatus.VOID]).filter(
                    Q(status=MarketStatus.CLOSED) | Q(close_time__lte=now)
                )
            elif status_filter == MarketStatus.RESOLVED:
                qs = qs.filter(status=MarketStatus.RESOLVED)
            elif status_filter == MarketStatus.VOID:
                qs = qs.filter(status=MarketStatus.VOID)
        return qs

    def get_serializer_class(self):
        if self.action in {"create", "update", "partial_update"}:
            return MarketWriteSerializer
        return MarketReadSerializer

    def perform_create(self, serializer):
        if not is_moderator(self.request.user):
            raise PermissionDenied("Только модераторы могут создавать вопросы.")
        serializer.save(created_by=self.request.user)

    def perform_update(self, serializer):
        if not is_moderator(self.request.user):
            raise PermissionDenied("Только модераторы могут редактировать вопросы.")
        serializer.save()

    @action(detail=True, methods=["post"])
    def forecast(self, request, pk=None):
        market = self.get_object()
        try:
            p = float(request.data.get("p"))
        except (TypeError, ValueError):
            return Response({"detail": "Некорректная вероятность."}, status=status.HTTP_400_BAD_REQUEST)

        rationale = request.data.get("rationale") or ""
        try:
            revision, snapshot = record_forecast(market=market, user=request.user, p=p, rationale=rationale)
        except DomainError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response(
            {
                "revision_id": revision.id,
                "consensus_snapshot_id": snapshot.id,
            },
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["get"])
    def revisions(self, request, pk=None):
        market = self.get_object()
        qs = ForecastRevision.objects.filter(market=market).select_related("user").order_by("-created_at")
        if request.query_params.get("me") in {"1", "true", "yes"} and not is_moderator(request.user):
            qs = qs.filter(user=request.user)
        serializer = ForecastRevisionSerializer(qs[:500], many=True)
        return Response(serializer.data)

    @action(detail=True, methods=["get"])
    def consensus(self, request, pk=None):
        market = self.get_object()
        consensus = compute_consensus_for_market(market=market)
        return Response(
            {
                "as_of": timezone.now(),
                "p_consensus": consensus.p_consensus,
                "sum_weight": consensus.sum_weight,
                "neff": consensus.neff,
                "last_activity_at": consensus.last_activity_at,
                "median_age_days": consensus.median_age_days,
            }
        )

    @action(detail=True, methods=["post"], permission_classes=[IsModerator])
    def close(self, request, pk=None):
        market = self.get_object()
        close_market(market=market)
        return Response({"detail": "Вопрос закрыт."})

    @action(detail=True, methods=["post"], permission_classes=[IsModerator])
    def resolve(self, request, pk=None):
        market = self.get_object()
        outcome = request.data.get("outcome")
        if outcome in {True, "true", "1", 1, "yes"}:
            outcome_bool = True
        elif outcome in {False, "false", "0", 0, "no"}:
            outcome_bool = False
        else:
            return Response({"detail": "Поле outcome должно быть логическим (true/false)."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            resolution = resolve_market(
                market=market,
                resolved_by=request.user,
                outcome=outcome_bool,
                evidence_url=request.data.get("evidence_url") or "",
                notes=request.data.get("notes") or "",
            )
        except DomainError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response({"resolution_id": resolution.id})

    @action(detail=True, methods=["post"], permission_classes=[IsModerator])
    def void(self, request, pk=None):
        market = self.get_object()
        try:
            resolution = void_market(
                market=market,
                voided_by=request.user,
                evidence_url=request.data.get("evidence_url") or "",
                notes=request.data.get("notes") or "",
            )
        except DomainError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

        return Response({"resolution_id": resolution.id})


class SeasonViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [IsAuthenticated]
    serializer_class = SeasonSerializer

    def get_queryset(self):
        return Season.objects.order_by("-start_at")

    @action(detail=False, methods=["get"])
    def active(self, request):
        season = get_or_create_active_season()
        serializer = SeasonSerializer(season)
        return Response(serializer.data)

    @action(detail=True, methods=["get"])
    def leaderboard(self, request, pk=None):
        season = self.get_object()
        if not LeaderboardEntry.objects.filter(season=season).exists() and Score.objects.filter(season=season).exists():
            recompute_leaderboard(season=season)
        entries = (
            LeaderboardEntry.objects.filter(season=season, rank__isnull=False)
            .select_related("user")
            .order_by("rank")[:100]
        )
        serializer = LeaderboardEntrySerializer(entries, many=True)
        return Response(serializer.data)


class MyPerformanceView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        scores = (
            Score.objects.filter(user=request.user)
            .select_related("market", "season")
            .order_by("-market__resolve_time", "-id")
        )
        serializer = ScoreSerializer(scores[:500], many=True)
        return Response(serializer.data)
