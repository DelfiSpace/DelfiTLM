"""Test that save_raw_frame skips duplicates and never overwrites a different frame
stored at the same timestamp."""
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock
from django.test import TestCase

from transmission.processing.influxdb_api import influxdb_api, RAW_MEASUREMENT


class _Record:  # pylint: disable=too-few-public-methods
    """Minimal stand-in for an InfluxDB query record."""

    def __init__(self, time, value):
        self.time = time
        self.value = value

    def get_time(self):
        """Time of the record"""
        return self.time

    def get_value(self):
        """Value of the record"""
        return self.value


class _Table:  # pylint: disable=too-few-public-methods
    """Minimal stand-in for an InfluxDB query table."""

    def __init__(self, records):
        self.records = records


TIME = datetime(2026, 12, 29, 10, 0, 0, 123456, tzinfo=timezone.utc)


class TestSaveRawFrame(TestCase):
    """save_raw_frame with a mocked InfluxDB."""

    def setUp(self):
        self.db = influxdb_api()
        self.query_api = MagicMock()
        self.write_api = MagicMock()
        self.db.query_api = self.query_api
        self.db.write_api = self.write_api

    def _stored(self, *records):
        self.query_api.query.return_value = [_Table([_Record(t, v) for t, v in records])]

    def _save(self, frame, timestamp=TIME):
        tlm = {"frame": frame, "user": "user1", "application": "satnogs"}
        return self.db.save_raw_frame("delfi_pq", "downlink", timestamp, tlm)

    def _written_time(self):
        point = self.write_api.write.call_args[0][2]
        self.assertEqual(point["measurement"], RAW_MEASUREMENT)
        return point["time"]

    def test_new_frame_keeps_its_timestamp(self):
        """A new frame at a free time is written unchanged"""
        self._stored()
        self.assertTrue(self._save("AABB"))
        self.assertEqual(self._written_time(), TIME)

    def test_duplicate_frame_is_not_written(self):
        """The same frame within the window is a duplicate"""
        self._stored((TIME + timedelta(milliseconds=50), "AABB"))
        self.assertFalse(self._save("AABB"))
        self.write_api.write.assert_not_called()

    def test_different_frame_at_same_time_is_shifted(self):
        """A different frame at the same time is moved 1 microsecond later"""
        self._stored((TIME, "CCDD"))
        self.assertTrue(self._save("AABB"))
        self.assertEqual(self._written_time(), TIME + timedelta(microseconds=1))

    def test_shift_skips_all_used_timestamps(self):
        """The shift continues past every timestamp already used"""
        self._stored((TIME, "CCDD"), (TIME + timedelta(microseconds=1), "EEFF"))
        self.assertTrue(self._save("AABB"))
        self.assertEqual(self._written_time(), TIME + timedelta(microseconds=2))

    def test_naive_timestamp_is_taken_as_utc(self):
        """A timestamp without timezone is treated as UTC"""
        self._stored((TIME, "CCDD"))
        self.assertTrue(self._save("AABB", timestamp=TIME.replace(tzinfo=None)))
        self.assertEqual(self._written_time(), TIME + timedelta(microseconds=1))
