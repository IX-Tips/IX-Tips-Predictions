from datetime import date
from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from predict.models import MatchOdds, MatchPrediction


class DuplicateFixtureAuditTests(TestCase):
    def create_fixture(self, match_id, **overrides):
        values = {
            "match_id": match_id,
            "competition": "KEN",
            "match_date": date(2026, 12, 10),
            "home_team": "Gor Mahia FC",
            "away_team": "AFC Leopards",
            "predicted_home_goals": 2,
            "predicted_away_goals": 1,
            "predicted_result": "Home",
            "status": "TIMED",
        }
        values.update(overrides)
        return MatchPrediction.objects.create(**values)

    def test_default_audit_is_read_only(self):
        self.create_fixture("provider-a")
        self.create_fixture("provider-b", home_team="Gor Mahia", status="TIMED")

        output = StringIO()
        call_command("audit_duplicate_fixtures", stdout=output)

        self.assertEqual(MatchPrediction.objects.count(), 2)
        self.assertIn("duplicate groups: 1", output.getvalue())
        self.assertIn("No database rows were changed", output.getvalue())

    def test_apply_skips_duplicates_with_conflicting_final_scores(self):
        self.create_fixture(
            "provider-a",
            status="FINISHED",
            actual_home_goals=2,
            actual_away_goals=0,
        )
        self.create_fixture(
            "provider-b",
            status="FINISHED",
            actual_home_goals=1,
            actual_away_goals=0,
        )

        output = StringIO()
        call_command("audit_duplicate_fixtures", "--apply", stdout=output)

        self.assertEqual(MatchPrediction.objects.count(), 2)
        self.assertIn("Skipped conflicting results", output.getvalue())

    def test_apply_merges_scores_and_odds_before_deleting_duplicate(self):
        first = self.create_fixture("provider-a")
        second = self.create_fixture(
            "provider-b",
            home_team="Gor Mahia",
            status="FINISHED",
            actual_home_goals=1,
            actual_away_goals=0,
            predicted_home_goals=None,
            predicted_away_goals=None,
            market_gg=True,
        )
        MatchOdds.objects.create(
            match=first,
            home_win=1.8,
            bookmaker="Book A",
            market_sources={"home": "The Odds API"},
        )
        MatchOdds.objects.create(
            match=second,
            draw=3.2,
            away_win=4.5,
            bookmaker="Book B",
            market_sources={"draw": "API-Football"},
        )

        output = StringIO()
        call_command("audit_duplicate_fixtures", "--apply", stdout=output)

        self.assertEqual(MatchPrediction.objects.count(), 1)
        keeper = MatchPrediction.objects.get()
        self.assertEqual(keeper.actual_home_goals, 1)
        self.assertEqual(keeper.actual_away_goals, 0)
        self.assertEqual(keeper.status, "FINISHED")
        self.assertEqual(keeper.predicted_home_goals, 2)
        self.assertEqual(keeper.predicted_away_goals, 1)
        self.assertTrue(keeper.market_gg)
        self.assertTrue(keeper.is_accurate)
        odds = MatchOdds.objects.get(match=keeper)
        self.assertEqual(odds.home_win, 1.8)
        self.assertEqual(odds.draw, 3.2)
        self.assertEqual(odds.away_win, 4.5)
        self.assertEqual(odds.market_sources["home"], "The Odds API")
        self.assertEqual(odds.market_sources["draw"], "API-Football")
