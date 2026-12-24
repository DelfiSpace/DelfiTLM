"""Tests for bucket reprocessing (all frames / failed frames)"""
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase
from influxdb_client.client.flux_table import FluxRecord, FluxTable

from transmission.processing.influxdb_api import influxdb_api
from transmission.processing.process_raw_bucket import process_raw_bucket

T0 = datetime(2023, 1, 1, tzinfo=timezone.utc)


def flux_tables(*rows):
    """One FluxTable with a record per row (dict of column values)"""
    table = FluxTable()
    table.records = [FluxRecord(0, values=row) for row in rows]
    return [table]


class MarkForReprocessingTest(SimpleTestCase):
    """influxdb_api.mark_raw_frames_for_reprocessing resets the flags of the selected raw frames"""

    def setUp(self):
        self.db = influxdb_api()
        self.query_api = MagicMock()
        self.write_api = MagicMock()
        self.db.query_api = self.query_api
        self.db.write_api = self.write_api

    def test_all_frames_are_reset(self):
        """Every raw frame gets processed=False and invalid=False, with its own time and tags"""
        self.query_api.query.return_value = flux_tables(
            {"_time": T0, "user": "station1", "application": "pytrack"},
            {"_time": T0, "user": "station2", "application": "network"})

        count = self.db.mark_raw_frames_for_reprocessing("delfi_pq", "downlink")

        self.assertEqual(count, 2)
        query = self.query_api.query.call_args.kwargs["query"]
        self.assertNotIn("r._value == true", query)
        bucket, link, points = self.write_api.write.call_args.args
        self.assertEqual((bucket, link), ("delfi_pq", "downlink"))
        self.assertEqual(points[1], {"measurement": "_raw", "time": T0,
                                     "tags": {"user": "station2", "application": "network"},
                                     "fields": {"processed": False, "invalid": False}})

    def test_only_invalid_filters_the_query(self):
        """With only_invalid, the query keeps only frames marked invalid"""
        self.query_api.query.return_value = flux_tables()
        count = self.db.mark_raw_frames_for_reprocessing("delfi_pq", "downlink", only_invalid=True)
        self.assertEqual(count, 0)
        self.assertIn("r._value == true", self.query_api.query.call_args.kwargs["query"])
        self.write_api.write.assert_not_called()


@patch("transmission.processing.process_raw_bucket.time.sleep")
@patch("transmission.processing.process_raw_bucket.process_retrieved_frames", return_value=0)
@patch("transmission.processing.process_raw_bucket.SatParsers")
@patch("transmission.processing.process_raw_bucket.influxdb_api")
class ProcessRawBucketTest(SimpleTestCase):
    """process_raw_bucket marks the right frames before running the normal processing loop"""

    def test_normal_processing_marks_nothing(self, db, *_):
        """Bucket Processing (new frames) does not reset any flags"""
        process_raw_bucket("delfi_pq", "downlink")
        db.return_value.mark_raw_frames_for_reprocessing.assert_not_called()

    def test_entire_bucket_both_links(self, db, *_):
        """Bucket Reprocessing (entire bucket) without a link resets all frames of both links"""
        db.return_value.mark_raw_frames_for_reprocessing.return_value = 0
        process_raw_bucket("delfi_pq", None, True, False)
        calls = db.return_value.mark_raw_frames_for_reprocessing.call_args_list
        self.assertEqual([(c.args, c.kwargs) for c in calls],
                         [(("delfi_pq", "uplink"), {"only_invalid": False}),
                          (("delfi_pq", "downlink"), {"only_invalid": False})])

    def test_failed_frames_one_link(self, db, *_):
        """Bucket Reprocessing (failed frames) for one link resets only the invalid frames of that link"""
        db.return_value.mark_raw_frames_for_reprocessing.return_value = 0
        process_raw_bucket("delfi_pq", "downlink", False, True)
        db.return_value.mark_raw_frames_for_reprocessing.assert_called_once_with(
            "delfi_pq", "downlink", only_invalid=True)
