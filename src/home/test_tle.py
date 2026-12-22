"""Tests for the TLE cache in get_tle"""
import json
import os
import tempfile
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.test import RequestFactory, SimpleTestCase

from home import views
from transmission.processing.satellites import TIME_FORMAT

OLD_TLE = ["SAT", "1 old", "2 old"]
NEW_TLE = ["SAT", "1 new", "2 new"]


class GetTleCacheTest(SimpleTestCase):
    """get_tle reuses a TLE for 6 hours and handles CelesTrak errors"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        os.makedirs(os.path.join(self.tmp.name, "home", "temp"))
        self.cwd = patch("home.views.os.getcwd", return_value=self.tmp.name)
        self.cwd.start()

    def tearDown(self):
        self.cwd.stop()
        self.tmp.cleanup()

    def store(self, age):
        """Write a cached TLE of the given age"""
        stamp = (datetime.now(timezone.utc).replace(tzinfo=None) - age).strftime(TIME_FORMAT)
        with open(os.path.join(self.tmp.name, "home", "temp", "tle.json"), "w", encoding="utf8") as file:
            json.dump({"123": {"tle": OLD_TLE, "timestamp": stamp}}, file)

    @patch("home.views.fetch_tle_from_celestrak", return_value=NEW_TLE)
    def test_recent_tle_is_reused(self, fetch):
        """A TLE younger than 6 hours is returned without asking CelesTrak"""
        self.store(timedelta(hours=1))
        self.assertEqual(views.get_tle("123"), OLD_TLE)
        fetch.assert_not_called()

    @patch("home.views.fetch_tle_from_celestrak", return_value=NEW_TLE)
    def test_tle_older_than_a_day_is_refreshed(self, fetch):
        """Whole days count: a TLE 3 days and 1 hour old is refreshed"""
        self.store(timedelta(days=3, hours=1))
        self.assertEqual(views.get_tle("123"), NEW_TLE)
        fetch.assert_called_once_with("123")

    @patch("home.views.fetch_tle_from_celestrak", side_effect=OSError("503"))
    def test_failed_refresh_keeps_old_tle(self, _):
        """If CelesTrak fails, the outdated TLE is still used"""
        self.store(timedelta(days=1))
        self.assertEqual(views.get_tle("123"), OLD_TLE)

    @patch("home.views.fetch_tle_from_celestrak", side_effect=OSError("503"))
    def test_failed_first_fetch_returns_none(self, _):
        """If CelesTrak fails and nothing is cached, get_tle returns None instead of raising"""
        self.assertIsNone(views.get_tle("123"))

    @patch("home.views.get_tle", return_value=None)
    def test_next_pass_without_tle(self, _):
        """The next-pass endpoint answers with an empty list when there is no TLE"""
        request = RequestFactory().get("/next-pass/123/")
        response = views.get_next_pass_over_delft(request, "123")
        self.assertEqual(json.loads(response.content), {"satellite": None, "passes": []})
