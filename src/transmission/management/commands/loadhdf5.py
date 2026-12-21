"""Load processed Delfi-C3 telemetry (HDF5 files, 2008-2021) into InfluxDB.

The files contain decoded values, not raw frames, so they are written directly into the
Housekeeping and Payload measurements of the satellite bucket, under the field names the XTCE
decoder uses, with the tag status=Valid. Empty values (NaN) are skipped. Rows with the same time
and the same values (one frame received by several stations) are kept once; different frames that
share a rounded reception time are shifted by 1 microsecond each, so none overwrites another.
Extra fields (hdf5_frameID, hdf5_userID and the orbit geometry) mark where the data came from.
"""
import glob
import os

import pandas as pd
from django.core.management.base import BaseCommand, CommandError
from influxdb_client.client.write_api import SYNCHRONOUS

from transmission.processing.influxdb_api import influxdb_api

TIME_COL = "corrected reception time (utc)"

# HDF5 column (after clean()) -> InfluxDB field
HOUSEKEEPING = {
    "bus voltage (V)": "bus_V_sys",
    "OBC current (mA)": "FM430_I",
    "OBC temperature (degC)": "OBC_T",
    "RAP1 rx current (mA)": "RAP1_Rx_I",
    "RAP1 tx current (mA)": "RAP1_Tx_I",
    "RAP1 temperature (degC)": "RAP1_T",
    "RAP2 rx current (mA)": "RAP2_Rx_I",
    "RAP2 tx current (mA)": "RAP2_Tx_I",
    "RAP2 temperature (degC)": "RAP2_T",
    "GaAs current Z+X+ (mA)": "SP_I_ZpXp",
    "GaAs current Z+X- (mA)": "SP_I_ZpXm",
    "GaAs current Z-Y+ (mA)": "SP_I_ZmYp",
    "GaAs current Z-Y- (mA)": "SP_I_ZmYm",
}
PAYLOAD = {
    "TFSC Z+X+ temperature (degC)": "TFSC_T_ZpXp",
    "TFSC Z+X- temperature (degC)": "TFSC_T_ZpXm",
    "TFSC Z-Y+ temperature (degC)": "TFSC_T_ZmYp",
    "TFSC Z-Y- temperature (degC)": "TFSC_T_ZmYm",
}
GEOMETRY = {
    "beta (deg)": "beta_deg",
    "fe": "eclipse_fraction",
    "theta (deg)": "theta_deg",
    "theta_T (deg)": "theta_T_deg",
}
DATASETS = {"housekeeping": ("Housekeeping", HOUSEKEEPING),
            "payload": ("Payload", PAYLOAD)}


def clean(col):
    """Fix the doubled closing brackets in some column names, e.g. 'beta (deg))'."""
    while col.endswith("))"):
        col = col[:-1]
    return col.strip()


def _fields(row, mapping):
    """Line-protocol field strings for the non-empty columns of mapping."""
    return [f"{name}={float(row[col])!r}" for col, name in mapping.items()
            if col in row and not pd.isna(row[col])]


def to_lines(df, measurement, mapping):
    """Turn one dataset into InfluxDB line-protocol strings. Returns (lines, unknown_columns)."""
    df = df.rename(columns=clean)
    known = set(mapping) | set(GEOMETRY) | {TIME_COL, "userID", "corrected reception time (jd)"}
    unknown = [c for c in df.columns if c not in known]
    df[TIME_COL] = pd.to_datetime(df[TIME_COL], utc=True)
    value_cols = [c for c in mapping if c in df.columns]
    df = df[~df.duplicated(subset=[TIME_COL] + value_cols)]
    times = df[TIME_COL] + pd.to_timedelta(df.groupby(TIME_COL).cumcount(), unit="us")
    lines = []
    for frame_id, timestamp, (_, row) in zip(df.index, times, df.iterrows()):
        fields = _fields(row, mapping)
        if not fields or pd.isna(timestamp):
            continue
        fields += _fields(row, GEOMETRY)
        fields.append(f"hdf5_frameID={int(frame_id)}i")
        if "userID" in row and not pd.isna(row["userID"]):
            fields.append(f"hdf5_userID={int(row['userID'])}i")
        lines.append(f"{measurement},status=Valid {','.join(fields)} {timestamp.value}")
    return lines, unknown


class Command(BaseCommand):
    """Django command class"""

    help = "Load processed Delfi-C3 telemetry from HDF5 files into InfluxDB"

    def add_arguments(self, parser):
        parser.add_argument("folder", help="folder with the delfi-c3-telemetry-processed-YYYY.h5 files")
        parser.add_argument("--years", nargs="*", help="only these years, e.g. --years 2008 2009")
        parser.add_argument("--dry-run", action="store_true", help="read and count, but do not write")
        parser.add_argument("--bucket", default="delfi_c3", help="InfluxDB bucket (default delfi_c3)")
        parser.add_argument("--batch", type=int, default=5000, help="lines per write request")

    def handle(self, *args, **options):
        """Read every file and write (or count) the points"""
        files = sorted(glob.glob(os.path.join(options["folder"], "**", "*.h5"), recursive=True))
        if options["years"]:
            files = [f for f in files if any(y in os.path.basename(f) for y in options["years"])]
        if not files:
            raise CommandError("No .h5 files found.")

        write_api = None
        if not options["dry_run"]:
            write_api = influxdb_api().client.write_api(write_options=SYNCHRONOUS)

        total = 0
        for path in files:
            for key, (measurement, mapping) in DATASETS.items():
                lines, unknown = to_lines(pd.read_hdf(path, key), measurement, mapping)
                message = f"{os.path.basename(path)} {measurement:12s} points={len(lines)}"
                if unknown:
                    message += f"  UNMAPPED COLUMNS: {unknown}"
                self.stdout.write(message)
                if write_api is not None:
                    for i in range(0, len(lines), options["batch"]):
                        write_api.write(bucket=options["bucket"], org="downlink",
                                        record=lines[i:i + options["batch"]])
                total += len(lines)
        self.stdout.write(f"{'Would write' if options['dry_run'] else 'Wrote'} {total} points.")
