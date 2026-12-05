from unittest.mock import Mock, patch

from django.test import SimpleTestCase

from predict.views import fetch_odds


class TheOddsApiCacheTests(SimpleTestCase):
    @patch("predict.views.cache.set")
    @patch("predict.views.cache.get", side_effect=[None, [{"home_team": "A", "away_team": "B"}]])
    @patch("predict.views.requests.get")
    def test_successful_response_is_cached_and_reused(self, get, cache_get, cache_set):
        response = Mock()
        response.status_code = 200
        response.headers = {
            "x-requests-used": "2",
            "x-requests-remaining": "498",
        }
        response.json.return_value = [{"home_team": "A", "away_team": "B"}]
        get.return_value = response

        with patch("predict.views.ODDS_API_KEY", "test-key"):
            first = fetch_odds("soccer_epl")
            second = fetch_odds("soccer_epl")

        self.assertEqual(first, second)
        get.assert_called_once()
        cache_set.assert_called_once()
        self.assertEqual(cache_set.call_args.args[0], "the_odds_api:v2:soccer_epl:eu:h2h,totals")
        self.assertEqual(cache_set.call_args.kwargs["timeout"], 60 * 60 * 24)

    @patch("predict.views.cache.set")
    @patch("predict.views.cache.get", return_value=None)
    @patch("predict.views.requests.get")
    def test_failed_response_is_not_cached(self, get, cache_get, cache_set):
        response = Mock()
        response.status_code = 429
        response.headers = {"x-requests-remaining": "0"}
        response.text = "quota exceeded"
        get.return_value = response

        with patch("predict.views.ODDS_API_KEY", "test-key"):
            self.assertEqual(fetch_odds("soccer_epl"), [])

        cache_set.assert_not_called()

    @patch("predict.views.requests.get")
    def test_missing_key_does_not_make_external_request(self, get):
        with patch("predict.views.ODDS_API_KEY", ""):
            self.assertEqual(fetch_odds("soccer_epl"), [])
        get.assert_not_called()
