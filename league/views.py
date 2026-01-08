from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from league.forms import ForecastForm, ResolveForm
from league.models import LeaderboardEntry, Market, MarketResolution, MarketStatus, Score
from league.permissions import is_moderator
from league.services import (
    DomainError,
    compute_consensus,
    get_or_create_active_season,
    record_forecast,
    recompute_leaderboard,
    render_markdown_safe,
    close_market,
    resolve_market,
    void_market,
)


def _visible_market_or_404(request: HttpRequest, *, market_id) -> Market:
    market = get_object_or_404(
        Market.objects.select_related("created_by", "restricted_group").prefetch_related("forecast_latests", "tags"),
        id=market_id,
    )
    if not market.can_view(request.user):
        raise Http404
    return market


@login_required
def home(request: HttpRequest) -> HttpResponse:
    return redirect("markets")


@login_required
def market_list(request: HttpRequest) -> HttpResponse:
    tab = request.GET.get("tab", "open")
    now = timezone.now()

    qs = Market.objects.select_related("created_by", "restricted_group").prefetch_related("forecast_latests", "tags")
    if not (request.user.is_staff or request.user.is_superuser):
        qs = qs.filter(
            Q(restricted_group__isnull=True, is_public=True)
            | Q(restricted_group__in=request.user.groups.all())
        )

    if tab == "open":
        qs = qs.exclude(status__in=[MarketStatus.RESOLVED, MarketStatus.VOID, MarketStatus.CLOSED]).filter(
            open_time__lte=now,
            close_time__gt=now,
        )
    elif tab == "closed":
        qs = qs.exclude(status__in=[MarketStatus.RESOLVED, MarketStatus.VOID]).filter(
            Q(status=MarketStatus.CLOSED) | Q(close_time__lte=now)
        )
    elif tab == "resolved":
        qs = qs.filter(status__in=[MarketStatus.RESOLVED, MarketStatus.VOID])

    markets = list(qs.order_by("close_time"))
    rows = []
    for market in markets:
        latest_list = list(market.forecast_latests.all())
        consensus = compute_consensus(market=market, latest_forecasts=latest_list, now=now)
        my_latest = next((f for f in latest_list if f.user_id == request.user.id), None)
        rows.append({"market": market, "consensus": consensus, "my_latest": my_latest})

    return render(
        request,
        "league/market_list.html",
        {
            "tab": tab,
            "rows": rows,
            "now": now,
        },
    )


@login_required
def market_detail(request: HttpRequest, market_id) -> HttpResponse:
    market = _visible_market_or_404(request, market_id=market_id)
    now = timezone.now()

    latest_list = list(market.forecast_latests.all())
    consensus = compute_consensus(market=market, latest_forecasts=latest_list, now=now)
    my_latest = next((f for f in latest_list if f.user_id == request.user.id), None)

    initial_p = my_latest.p if my_latest else consensus.p_consensus
    initial_pct = int(round(initial_p * 100))
    initial_pct = min(int(round(market.p_max * 100)), max(int(round(market.p_min * 100)), initial_pct))
    forecast_form = ForecastForm(market=market, initial={"p_pct": initial_pct})

    resolution = None
    try:
        resolution = market.resolution
    except MarketResolution.DoesNotExist:
        pass

    snapshots = list(market.consensus_snapshots.order_by("-as_of")[:120])
    snapshots.reverse()
    history_labels = [timezone.localtime(s.as_of).isoformat() for s in snapshots]
    history_values = [round(float(s.p_consensus), 6) for s in snapshots]

    return render(
        request,
        "league/market_detail.html",
        {
            "market": market,
            "consensus": consensus,
            "my_latest": my_latest,
            "forecast_form": forecast_form,
            "forecast_error": None,
            "can_forecast": market.is_open_for_forecasting(now=now),
            "is_moderator": is_moderator(request.user),
            "resolve_form": ResolveForm(),
            "resolution": resolution,
            "description_html": render_markdown_safe(market.description),
            "resolution_source_html": render_markdown_safe(market.resolution_source),
            "consensus_history": snapshots,
            "consensus_history_labels": history_labels,
            "consensus_history_values": history_values,
        },
    )


@login_required
def market_forecast(request: HttpRequest, market_id) -> HttpResponse:
    market = _visible_market_or_404(request, market_id=market_id)
    now = timezone.now()

    if request.method != "POST":
        return redirect("market_detail", market_id=market.id)

    form = ForecastForm(request.POST, market=market)
    forecast_error = None
    if form.is_valid():
        p = form.cleaned_data["p_pct"] / 100.0
        rationale = form.cleaned_data.get("rationale") or ""
        try:
            record_forecast(market=market, user=request.user, p=p, rationale=rationale, now=now)
        except DomainError as exc:
            forecast_error = str(exc)
    else:
        forecast_error = "Введите корректную вероятность."

    market = _visible_market_or_404(request, market_id=market_id)
    latest_list = list(market.forecast_latests.all())
    consensus = compute_consensus(market=market, latest_forecasts=latest_list, now=now)
    my_latest = next((f for f in latest_list if f.user_id == request.user.id), None)

    initial_p = my_latest.p if my_latest else consensus.p_consensus
    initial_pct = int(round(initial_p * 100))
    initial_pct = min(int(round(market.p_max * 100)), max(int(round(market.p_min * 100)), initial_pct))
    forecast_form = ForecastForm(market=market, initial={"p_pct": initial_pct})

    if request.headers.get("HX-Request") == "true":
        return render(
            request,
            "league/_market_dynamic.html",
            {
                "market": market,
                "consensus": consensus,
                "my_latest": my_latest,
                "forecast_form": forecast_form,
                "forecast_error": forecast_error,
                "can_forecast": market.is_open_for_forecasting(now=now),
            },
        )

    if forecast_error:
        messages.error(request, forecast_error)
    else:
        messages.success(request, "Прогноз отправлен.")
    return redirect("market_detail", market_id=market.id)


@login_required
def market_close(request: HttpRequest, market_id) -> HttpResponse:
    if not is_moderator(request.user):
        return HttpResponseForbidden()
    market = _visible_market_or_404(request, market_id=market_id)
    if request.method == "POST":
        close_market(market=market)
        messages.success(request, "Вопрос закрыт.")
    return redirect("market_detail", market_id=market.id)


@login_required
def market_resolve(request: HttpRequest, market_id) -> HttpResponse:
    if not is_moderator(request.user):
        return HttpResponseForbidden()
    market = _visible_market_or_404(request, market_id=market_id)

    if request.method != "POST":
        return redirect("market_detail", market_id=market.id)

    form = ResolveForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Некорректная форма разрешения.")
        return redirect("market_detail", market_id=market.id)

    outcome = form.cleaned_data["outcome"] == "yes"
    try:
        resolve_market(
            market=market,
            resolved_by=request.user,
            outcome=outcome,
            evidence_url=form.cleaned_data.get("evidence_url") or "",
            notes=form.cleaned_data.get("notes") or "",
        )
    except DomainError as exc:
        messages.error(request, str(exc))
        return redirect("market_detail", market_id=market.id)

    messages.success(request, "Вопрос разрешён; таблица лидеров обновлена.")
    return redirect("market_detail", market_id=market.id)


@login_required
def market_void(request: HttpRequest, market_id) -> HttpResponse:
    if not is_moderator(request.user):
        return HttpResponseForbidden()
    market = _visible_market_or_404(request, market_id=market_id)

    if request.method == "POST":
        try:
            void_market(market=market, voided_by=request.user)
            messages.success(request, "Вопрос аннулирован.")
        except DomainError as exc:
            messages.error(request, str(exc))
    return redirect("market_detail", market_id=market.id)


@login_required
def leaderboard(request: HttpRequest) -> HttpResponse:
    season = get_or_create_active_season()
    if not LeaderboardEntry.objects.filter(season=season).exists() and Score.objects.filter(season=season).exists():
        recompute_leaderboard(season=season)

    top_entries = (
        LeaderboardEntry.objects.filter(season=season, rank__isnull=False)
        .select_related("user")
        .order_by("rank")[:10]
    )
    my_entry = (
        LeaderboardEntry.objects.filter(season=season, user=request.user)
        .select_related("user")
        .first()
    )

    return render(
        request,
        "league/leaderboard.html",
        {
            "season": season,
            "top_entries": top_entries,
            "my_entry": my_entry,
        },
    )


@login_required
def my_performance(request: HttpRequest) -> HttpResponse:
    scores = (
        Score.objects.filter(user=request.user)
        .select_related("market", "season")
        .order_by("-market__resolve_time", "-id")
    )
    return render(request, "league/my_performance.html", {"scores": scores})
