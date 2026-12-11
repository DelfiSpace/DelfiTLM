"""Tests for the loadhdf5 management command"""
import os
import tempfile
from io import StringIO
from unittest.mock import patch

import numpy as np
import pandas as pd
from django.core.management import call_command
from django.test import SimpleTestCase

from transmission.management.commands.loadhdf5 import HOUSEKEEPING, PAYLOAD, to_lines

# 2009-01-05 10:14:31 UTC in nanoseconds
T0 = 1231150471000000000


def housekeeping_rows():
    """Same frame from two stations, plus a different frame at the same rounded time"""
    return pd.DataFrame({
        "userID": [3, 129, 3],
        "corrected reception time (utc))": ["2009-01-05 10:14:31.000"] * 3,
        "beta (deg))": [29.9, 29.9, 29.9],
        "OBC temperature (degC)": [-2.0625, -2.0625, -1.5],
        "RAP1 temperature (degC)": [np.nan, np.nan, np.nan],
    }, index=pd.Index([1, 2, 3], name="frameID"))


def payload_rows():
    """One row with a value and one row with only empty values"""
    return pd.DataFrame({
        "userID": [203, 203],
        "corrected reception time (utc))": ["2009-01-05 10:20:12.000", "2009-01-05 10:20:16.000"],
        "TFSC Z+X+ temperature (degC)": [-78.043, np.nan],
        "TFSC Z-Y- temperature (degC)": [-8.135, np.nan],
    }, index=pd.Index([10, 11], name="frameID"))


class ToLinesTest(SimpleTestCase):
    """Conversion of HDF5 rows to InfluxDB line protocol"""

    def test_duplicates_dropped_and_shared_times_nudged(self):
        """One frame from two stations is kept once; a different frame at the same time is moved 1 us"""
        lines, unknown = to_lines(housekeeping_rows(), "Housekeeping", HOUSEKEEPING)
        self.assertEqual(unknown, [])
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith("Housekeeping,status=Valid OBC_T=-2.0625,"))
        self.assertTrue(lines[0].endswith(f" {T0}"))
        self.assertIn("OBC_T=-1.5,", lines[1])
        self.assertTrue(lines[1].endswith(f" {T0 + 1000}"))

    def test_empty_values_skipped_and_extra_fields_added(self):
        """NaN values are left out; geometry and the original IDs are stored as fields"""
        lines, _ = to_lines(housekeeping_rows(), "Housekeeping", HOUSEKEEPING)
        self.assertNotIn("RAP1_T", lines[0])
        self.assertIn("beta_deg=29.9", lines[0])
        self.assertIn("hdf5_frameID=1i", lines[0])
        self.assertIn("hdf5_userID=3i", lines[0])

    def test_rows_without_values_are_skipped(self):
        """A row whose mapped values are all empty gives no point"""
        lines, _ = to_lines(payload_rows(), "Payload", PAYLOAD)
        self.assertEqual(len(lines), 1)
        self.assertIn("TFSC_T_ZpXp=-78.043", lines[0])

    def test_unknown_columns_are_reported(self):
        """Columns the command does not know are listed instead of silently dropped"""
        rows = housekeeping_rows()
        rows["something new"] = 1.0
        _, unknown = to_lines(rows, "Housekeeping", HOUSEKEEPING)
        self.assertEqual(unknown, ["something new"])


class LoadHdf5CommandTest(SimpleTestCase):
    """The command reads the files and writes the points to InfluxDB"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        path = os.path.join(self.tmp.name, "delfi-c3-telemetry-processed-2009.h5")
        housekeeping_rows().to_hdf(path, key="housekeeping")
        payload_rows().to_hdf(path, key="payload")

    def tearDown(self):
        self.tmp.cleanup()

    @patch("transmission.management.commands.loadhdf5.influxdb_api")
    def test_writes_all_points(self, mock_api):
        """All points are written to the delfi_c3 bucket, in batches"""
        out = StringIO()
        call_command("loadhdf5", self.tmp.name, "--batch", "1", stdout=out)
        write = mock_api.return_value.client.write_api.return_value.write
        self.assertEqual(write.call_count, 3)
        self.assertEqual(write.call_args.kwargs["bucket"], "delfi_c3")
        self.assertIn("Wrote 3 points.", out.getvalue())

    @patch("transmission.management.commands.loadhdf5.influxdb_api")
    def test_dry_run_writes_nothing(self, mock_api):
        """--dry-run only counts"""
        out = StringIO()
        call_command("loadhdf5", self.tmp.name, "--dry-run", stdout=out)
        mock_api.assert_not_called()
        self.assertIn("Would write 3 points.", out.getvalue())
