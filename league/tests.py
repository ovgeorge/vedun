from __future__ import annotations

import math
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from league.models import ForecastLatest, ForecastRevision, Market, MarketStatus, Season
from league.services import (
    DomainError,
    compute_consensus_for_market,
    compute_log_score,
    record_forecast,
    score_market,
)


User = get_user_model()


class ConsensusTests(TestCase):
    def test_consensus_symmetric_returns_prior(self):
        now = timezone.now()
        creator = User.objects.create_user(email="creator@example.com", display_name="Creator")
        user_a = User.objects.create_user(email="a@example.com", display_name="A")
        user_b = User.objects.create_user(email="b@example.com", display_name="B")

        market = Market.objects.create(
            title="Symmetry",
            description="",
            created_by=creator,
            status=MarketStatus.OPEN,
            open_time=now - timedelta(days=1),
            close_time=now + timedelta(days=1),
            half_life_days=30.0,
            prior_p=0.5,
            prior_weight=2.0,
        )

        rev_a = ForecastRevision.objects.create(market=market, user=user_a, p=0.2)
        ForecastLatest.objects.create(
            market=market,
            user=user_a,
            p=0.2,
            updated_at=now,
            latest_revision=rev_a,
        )

        rev_b = ForecastRevision.objects.create(market=market, user=user_b, p=0.8)
        ForecastLatest.objects.create(
            market=market,
            user=user_b,
            p=0.8,
            updated_at=now,
            latest_revision=rev_b,
        )

        consensus = compute_consensus_for_market(market=market, now=now)
        self.assertAlmostEqual(consensus.p_consensus, 0.5, places=6)
        self.assertAlmostEqual(consensus.neff, 2.0, places=6)

    def test_consensus_decays_toward_prior_when_stale(self):
        now = timezone.now()
        creator = User.objects.create_user(email="creator@example.com", display_name="Creator")
        user_a = User.objects.create_user(email="a@example.com", display_name="A")

        market = Market.objects.create(
            title="Decay",
            description="",
            created_by=creator,
            status=MarketStatus.OPEN,
            open_time=now - timedelta(days=1),
            close_time=now + timedelta(days=1),
            half_life_days=1.0,
            prior_p=0.5,
            prior_weight=2.0,
            p_min=0.01,
            p_max=0.99,
        )

        rev = ForecastRevision.objects.create(market=market, user=user_a, p=0.99)
        latest = ForecastLatest.objects.create(
            market=market,
            user=user_a,
            p=0.99,
            updated_at=now,
            latest_revision=rev,
        )

        fresh = compute_consensus_for_market(market=market, now=now).p_consensus

        latest.updated_at = now - timedelta(days=10)
        latest.save(update_fields=["updated_at"])
        stale = compute_consensus_for_market(market=market, now=now).p_consensus

        self.assertGreater(fresh, 0.5)
        self.assertGreater(stale, 0.5)
        self.assertLess(stale, fresh)
        self.assertLess(abs(stale - 0.5), abs(fresh - 0.5))


class ScoringTests(TestCase):
    def test_freeze_snapshot_selection(self):
        now = timezone.now()
        creator = User.objects.create_user(email="creator@example.com", display_name="Creator")
        user_a = User.objects.create_user(email="a@example.com", display_name="A")
        user_b = User.objects.create_user(email="b@example.com", display_name="B")

        market = Market.objects.create(
            title="Freeze",
            description="",
            created_by=creator,
            status=MarketStatus.CLOSED,
            open_time=now - timedelta(days=3),
            close_time=now,
            freeze_delta_hours=24,
            half_life_days=30.0,
        )
        season = Season.objects.create(
            name="test-season",
            start_at=now - timedelta(days=30),
            end_at=now + timedelta(days=30),
            min_markets_to_rank=1,
        )

        freeze_time = market.freeze_time()

        rev_before = ForecastRevision.objects.create(market=market, user=user_a, p=0.7)
        ForecastRevision.objects.filter(pk=rev_before.pk).update(created_at=freeze_time - timedelta(hours=1))

        rev_after = ForecastRevision.objects.create(market=market, user=user_a, p=0.9)
        ForecastRevision.objects.filter(pk=rev_after.pk).update(created_at=freeze_time + timedelta(hours=1))

        rev_only_after = ForecastRevision.objects.create(market=market, user=user_b, p=0.2)
        ForecastRevision.objects.filter(pk=rev_only_after.pk).update(created_at=freeze_time + timedelta(hours=2))

        created = score_market(market=market, season=season, outcome=True)
        self.assertEqual(created, 1)

        score = market.scores.get()
        self.assertAlmostEqual(score.p_snapshot, 0.7, places=6)
        self.assertEqual(score.snapshot_time, freeze_time)

    def test_log_score_clamps_probability(self):
        now = timezone.now()
        creator = User.objects.create_user(email="creator@example.com", display_name="Creator")
        market = Market.objects.create(
            title="Clamp",
            description="",
            created_by=creator,
            status=MarketStatus.CLOSED,
            open_time=now - timedelta(days=3),
            close_time=now - timedelta(days=1),
            p_min=0.01,
            p_max=0.99,
        )

        raw, _scaled = compute_log_score(p_snapshot=1.0, outcome=True, market=market)
        self.assertAlmostEqual(raw, math.log(0.99), places=9)

        raw2, _scaled2 = compute_log_score(p_snapshot=0.0, outcome=False, market=market)
        self.assertAlmostEqual(raw2, math.log(1.0 - 0.01), places=9)

    def test_record_forecast_validates_bounds(self):
        now = timezone.now()
        creator = User.objects.create_user(email="creator@example.com", display_name="Creator")
        user = User.objects.create_user(email="u@example.com", display_name="U")
        market = Market.objects.create(
            title="Bounds",
            description="",
            created_by=creator,
            status=MarketStatus.OPEN,
            open_time=now - timedelta(days=1),
            close_time=now + timedelta(days=1),
            p_min=0.01,
            p_max=0.99,
        )

        with self.assertRaises(DomainError):
            record_forecast(market=market, user=user, p=0.0, now=now)
