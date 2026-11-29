from unittest import TestCase
from unittest.mock import patch
from types import SimpleNamespace
from datetime import date, timedelta

import pandas as pd

from predict.views import (
    normalize_display_competition_name,
    normalize_display_team_name,
    team_initials,
)
from predict.utils import (
    build_fixture_features,
    build_training_features,
    score_top_pick_markets,
    scoreline_predictions,
)


class PredictionFeatureEngineeringTests(TestCase):
    def test_fixture_features_reflect_current_form_and_venue_splits(self):
        history = pd.DataFrame(
            [
                {
                    "home_team": "Alpha",
                    "away_team": "Beta",
                    "home_goals": 3,
                    "away_goals": 0,
                    "utc_date": "2025-01-01",
                },
                {
                    "home_team": "Alpha",
                    "away_team": "Gamma",
                    "home_goals": 2,
                    "away_goals": 0,
                    "utc_date": "2025-01-08",
                },
                {
                    "home_team": "Delta",
                    "away_team": "Beta",
                    "home_goals": 2,
                    "away_goals": 0,
                    "utc_date": "2025-01-15",
                },
                {
                    "home_team": "Epsilon",
                    "away_team": "Beta",
                    "home_goals": 1,
                    "away_goals": 0,
                    "utc_date": "2025-01-22",
                },
            ]
        )

        _, _, _, context = build_training_features(history, lookback=4)
        features = build_fixture_features("Alpha", "Beta", context).iloc[0]

        self.assertGreater(features["home_form"], features["away_form"])
        self.assertGreater(features["home_recent_scored"], features["away_recent_scored"])
        self.assertGreater(features["home_strength"], features["away_strength"])
        self.assertGreaterEqual(features["h2h_home_points"], 1.5)
        self.assertGreater(features["elo_gap"], 0)
        self.assertGreater(features["elo_home_win_prob"], 0.5)

    def test_feature_schema_contains_bias_reduction_signals(self):
        history = pd.DataFrame(
            [
                {
                    "home_team": "Alpha",
                    "away_team": "Beta",
                    "home_goals": 1,
                    "away_goals": 1,
                    "utc_date": "2025-02-01",
                }
            ]
        )

        X, _, _, context = build_training_features(history, lookback=3)

        self.assertIn("home_rest_days", X.columns)
        self.assertIn("away_clean_sheet_rate", X.columns)
        self.assertIn("venue_attack_gap", X.columns)
        self.assertIn("h2h_goal_diff", X.columns)
        self.assertIn("home_elo", X.columns)
        self.assertIn("elo_gap", X.columns)
        self.assertIn("elo_home_win_prob", X.columns)
        self.assertEqual(list(X.columns), context["feature_columns"])

    def test_top_pick_market_scoring_supports_win_and_under_markets(self):
        history = pd.DataFrame(
            [
                {"home_team": "Alpha", "away_team": "Beta", "home_goals": 1, "away_goals": 0, "utc_date": "2025-01-01"},
                {"home_team": "Alpha", "away_team": "Gamma", "home_goals": 2, "away_goals": 0, "utc_date": "2025-01-08"},
                {"home_team": "Delta", "away_team": "Beta", "home_goals": 1, "away_goals": 0, "utc_date": "2025-01-15"},
                {"home_team": "Epsilon", "away_team": "Beta", "home_goals": 1, "away_goals": 0, "utc_date": "2025-01-22"},
            ]
        )

        _, _, _, context = build_training_features(history, lookback=4)
        match_prediction = SimpleNamespace(
            home_team="Alpha",
            away_team="Beta",
            predicted_home_goals=1,
            predicted_away_goals=0,
        )

        ranked_markets, _ = score_top_pick_markets(match_prediction, context)

        self.assertEqual(ranked_markets[0][0], "1")
        self.assertIn("Under 2.5", {market for market, _ in ranked_markets[:3]})

    def test_top_pick_market_scoring_supports_team_totals_and_half_markets(self):
        history = pd.DataFrame(
            [
                {"home_team": "Alpha", "away_team": "Beta", "home_goals": 3, "away_goals": 1, "utc_date": "2025-01-01"},
                {"home_team": "Alpha", "away_team": "Gamma", "home_goals": 2, "away_goals": 0, "utc_date": "2025-01-08"},
                {"home_team": "Delta", "away_team": "Beta", "home_goals": 2, "away_goals": 1, "utc_date": "2025-01-15"},
                {"home_team": "Alpha", "away_team": "Beta", "home_goals": 2, "away_goals": 1, "utc_date": "2025-01-22"},
            ]
        )

        _, _, _, context = build_training_features(history, lookback=4)
        match_prediction = SimpleNamespace(
            home_team="Alpha",
            away_team="Beta",
            predicted_home_goals=2,
            predicted_away_goals=1,
        )

        ranked_markets, _ = score_top_pick_markets(match_prediction, context)
        top_markets = {market for market, _ in ranked_markets[:6]}

        self.assertIn("Home Team Over 1.0", top_markets)
        self.assertIn("Any Team Over 1.5", top_markets)



class SportsEventsFixtureFallbackTests(TestCase):
    def test_future_lookup_anchors_seven_day_window_to_requested_date(self):
        from predict.external_fixture_providers import sportsevents_fetch_matches_by_date

        target_day = date.today() + timedelta(days=12)
        payload = {
            "data": [{
                "id": 98765,
                "teamHome": "Alpha",
                "teamAway": "Beta",
                "startsAt": f"{target_day.isoformat()}T12:00:00Z",
            }]
        }
        with (
            patch("predict.external_fixture_providers._se_tournament_id", return_value=151267),
            patch("predict.external_fixture_providers.cache.get", return_value=None),
            patch("predict.external_fixture_providers.cache.set") as cache_set,
            patch("predict.external_fixture_providers._get_json", return_value=payload) as get_json,
        ):
            result = sportsevents_fetch_matches_by_date("GHA", target_day.isoformat())

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["homeTeam"]["name"], "Alpha")
        self.assertEqual(get_json.call_args.kwargs["params"]["from"], target_day.isoformat())
        self.assertEqual(
            get_json.call_args.kwargs["params"]["to"],
            (target_day + timedelta(days=7)).isoformat(),
        )
        cache_set.assert_called_once()


    @patch("predict.external_fixture_providers.sportsevents_fetch_matches_by_date")
    @patch("predict.openfootball.fetch_matches_by_date")
    def test_openfootball_remains_primary_when_it_has_fixtures(self, openfootball, sportsevents):
        expected = [{"id": "OF-1"}]
        openfootball.return_value = expected

        from predict.providers import of_fetch_matches_by_date
        result = of_fetch_matches_by_date("GHA", "2026-12-06")

        self.assertEqual(result, expected)
        sportsevents.assert_not_called()

    @patch("predict.external_fixture_providers.sportsevents_fetch_matches_by_date")
    @patch("predict.openfootball.fetch_matches_by_date", return_value=[])
    def test_verified_competition_uses_sportsevents_when_openfootball_is_empty(
        self, openfootball, sportsevents
    ):
        expected = [{"id": "SE-1"}]
        sportsevents.return_value = expected

        from predict.providers import of_fetch_matches_by_date
        result = of_fetch_matches_by_date("GHA", "2026-12-06")

        self.assertEqual(result, expected)
        sportsevents.assert_called_once_with("GHA", "2026-12-06")

    @patch("predict.external_fixture_providers.sportsevents_fetch_matches_by_date")
    @patch("predict.openfootball.fetch_matches_by_date", return_value=[])
    def test_unverified_competition_does_not_call_sportsevents(
        self, openfootball, sportsevents
    ):
        from predict.providers import of_fetch_matches_by_date
        result = of_fetch_matches_by_date("ALG", "2026-12-06")

        self.assertEqual(result, [])
        sportsevents.assert_not_called()


class TeamDisplayFormattingTests(TestCase):
    def test_normalize_display_team_name_removes_common_suffixes(self):
        self.assertEqual(
            normalize_display_team_name("Bayer 04 Leverkusen FC", max_length=24),
            "Bayer 04 Leverkusen",
        )
        self.assertEqual(
            normalize_display_team_name("CS Cristal", max_length=24),
            "CS Cristal",
        )

    def test_normalize_display_team_name_shortens_long_names(self):
        self.assertEqual(
            normalize_display_team_name("Brighton and Hove Albion", max_length=18),
            "B. a. H. Albion",
        )

    def test_team_initials_handles_multiword_and_single_names(self):
        self.assertEqual(team_initials("Arsenal"), "AR")
        self.assertEqual(team_initials("Botafogo FR"), "BF")

    def test_normalize_display_competition_name_prefers_known_labels(self):
        self.assertEqual(normalize_display_competition_name("UEFA Champions League", code="CL"), "UCL")
        self.assertEqual(normalize_display_competition_name("Campeonato Brasileiro Serie A", code="BSA"), "BSA")

    def test_normalize_display_competition_name_cleans_unknown_labels(self):
        self.assertEqual(
            normalize_display_competition_name("FIFA World Cup Qualifiers"),
            "WC Qualifie…",
        )


class ScorelinePredictionTests(TestCase):
    def test_scoreline_predictions_return_top_ranked_scorelines(self):
        scorelines = scoreline_predictions(2, 1, max_goals=4, top_n=3)

        self.assertEqual(len(scorelines), 3)
        self.assertGreaterEqual(scorelines[0]["percent"], scorelines[1]["percent"])
        self.assertIn("score", scorelines[0])
        self.assertIn("-", scorelines[0]["score"])
        self.assertLessEqual(sum(item["percent"] for item in scorelines), 100.0)
        self.assertIn("top_share_percent", scorelines[0])

    def test_scoreline_predictions_expand_goal_ceiling_for_high_scoring_matches(self):
        scorelines = scoreline_predictions(5.2, 1.1, top_n=5)

        self.assertEqual(len(scorelines), 5)
        self.assertTrue(any(item["home_goals"] >= 5 for item in scorelines))

    def test_scoreline_predictions_favor_tight_low_score_outcomes_in_balanced_match(self):
        scorelines = scoreline_predictions(0.9, 0.8, max_goals=4, top_n=4)
        score_map = {item["score"]: item["percent"] for item in scorelines}

        self.assertIn("0-0", score_map)
        self.assertIn("1-1", score_map)
        self.assertGreaterEqual(score_map["0-0"], score_map.get("0-2", 0.0))



class HighScoringScorelineTests(TestCase):
    def test_high_goal_rates_allow_three_three_and_three_two_predictions(self):
        scorelines = scoreline_predictions(3.0, 3.0, top_n=5)
        scores = {item["score"] for item in scorelines}
        self.assertIn("3-3", scores)
        self.assertIn("3-2", scores)


class TeamDisplayAliasTests(TestCase):
    def test_verified_arabic_aliases_are_displayed_in_english(self):
        cases = {
            "البنك الأهلي": "National Bank Of Egypt",
            "الجونة": "El Gouna",
            "طلائع الجيش": "Tala'ea El Gaish",
            "وادي دجلة": "Wadi Degla",
            "الاتحاد السكندري": "Al Ittihad Alexandria",
            "المقاولون العرب": "Arab Contractors",
            "سيراميكا كليوباترا": "Ceramica Cleopatra",
        }
        for original, expected in cases.items():
            with self.subTest(original=original):
                self.assertEqual(normalize_display_team_name(original, max_length=40), expected)

    def test_unmapped_arabic_name_does_not_leak_arabic_script(self):
        result = normalize_display_team_name("اسم فريق غير معروف", max_length=40)
        self.assertFalse(any(0x0600 <= ord(char) <= 0x06FF for char in result))

    def test_english_team_name_behavior_is_preserved(self):
        self.assertEqual(normalize_display_team_name("Manchester United"), "Manchester Utd")
