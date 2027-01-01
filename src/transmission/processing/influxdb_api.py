"""Methods for saving raw data frames and retrieving the influxdb API."""
from datetime import datetime, timedelta, timezone
from influxdb_client import InfluxDBClient
from influxdb_client.client.write_api import SYNCHRONOUS
from influxdb_client.rest import ApiException
from django.conf import settings

RAW_MEASUREMENT = "_raw"
DATETIME_FORMAT_STRING = "%Y-%m-%dT%H:%M:%S.%fZ"


def _as_utc(timestamp: datetime) -> datetime:
    """Return the timestamp as a timezone-aware UTC datetime (naive timestamps are taken as UTC),
    so times from the request and from InfluxDB can be compared."""
    if timestamp.tzinfo is None:
        return timestamp.replace(tzinfo=timezone.utc)
    return timestamp.astimezone(timezone.utc)


class influxdb_api:  # pylint: disable=invalid-name
    """Class interfcing with InfluxDB"""

    def __init__(self):
        self.url = settings.INFLUXDB['HOST'] + ":" + str(settings.INFLUXDB['PORT'])
        self.token = settings.INFLUXDB['TOKEN']
        self.client = InfluxDBClient(url=self.url, token=self.token)
        self.buckets_api = None
        self.organizations_api = None
        self.write_api = None
        self.query_api = None


    def _get_buckets_api(self):
        if self.buckets_api is None:
            self.buckets_api = self.client.buckets_api()
        return self.buckets_api


    def _get_organizations_api(self):
        if self.organizations_api is None:
            self.organizations_api = self.client.organizations_api()
        return self.organizations_api


    def _get_query_api(self):
        if self.query_api is None:
            self.query_api = self.client.query_api()
        return self.query_api


    def _get_write_api(self):
        if self.write_api is None:
            self.write_api = self.client.write_api(write_options=SYNCHRONOUS)
        return self.write_api


    def init_database(self, satellites):
        """Initialize the database."""

        try:
            self._get_organizations_api().find_organizations(org="downlink")
        except ApiException:
            self._get_organizations_api().create_organization('downlink')

        try:
            self._get_organizations_api().find_organizations(org="uplink")
        except ApiException:
            self._get_organizations_api().create_organization('uplink')

        for sat in satellites:
            try:
                self._get_buckets_api().find_buckets(name=sat, org="downlink")
            except ApiException:
                self._get_buckets_api().create_bucket(bucket_name=sat, org="downlink")

            try:
                self._get_buckets_api().find_buckets(name=sat, org="uplink")
            except ApiException:
                self._get_buckets_api().create_bucket(bucket_name=sat, org="uplink")

    def get_last_received_frame(self, satellite: str):
        """Retrieve the last received frame for the specified satellite from the raw
        data bucket."""

        query = f'''from(bucket: "{satellite}")
            |> range(start: 0)
            |> filter(fn: (r) => r["_measurement"] == "{RAW_MEASUREMENT}")
            |> filter(fn: (r) => r["_field"] == "processed")
            |> group()
            |> last()
            '''

        ret = self._get_query_api().query(query=query, org="downlink")

        if len(ret) > 0:
            # data received found in bucket
            return ret[0].records[0]["_time"]

        # no result found
        return None


    def get_raw_frames_to_process(self, satellite: str, link: str, frames: int = 100):
        """Retrieve the first raw frames to process"""

        get_frames_to_process = f'''
            from(bucket: "{satellite}")
            |> range(start: 0, stop: now())
            |> filter(fn: (r) => r._measurement == "{RAW_MEASUREMENT}")
            |> filter(fn: (r) => r["_field"] == "processed" or
                r["_field"] == "frame" or
                r["_field"] == "user")
            |> pivot(rowKey:["_time"], columnKey: ["_field"], valueColumn: "_value")
            |> filter(fn: (r) => r[\"processed\"] == false)
            |> sort(columns: ["_time"], desc: false)  
            |> limit(n:{frames}, offset: 0)'''

        # query result as dataframe
        dataframe = self._get_query_api().query_data_frame(query=get_frames_to_process, org=link)
        return dataframe


    def save_raw_frame(self, satellite: str, link: str, timestamp: datetime, tlm: dict,
                       window: float = 0.1) -> bool:
        """Write frame to corresponding satellite table (if not already stored).
        Returns True if the frame was stored and False otherwise (if the frame is already stored).
        A frame counts as already stored if the same frame exists within +/- window seconds.
        If a different frame is already stored at exactly the same timestamp, the timestamp is
        shifted by 1 microsecond until it is free: InfluxDB identifies a point by its measurement,
        tags and time, so writing it unchanged would overwrite the other frame.
        Also store the frame with processed = False."""

        time_range_start = (timestamp - timedelta(seconds=window)).strftime(DATETIME_FORMAT_STRING)
        time_range_stop = (timestamp + timedelta(seconds=window)).strftime(DATETIME_FORMAT_STRING)

        # all frames stored around this time (usually only a few)
        query = f'''from(bucket: "{satellite}")
            |> range(start: {time_range_start}, stop: {time_range_stop})
            |> filter(fn: (r) => r._measurement == "{RAW_MEASUREMENT}")
            |> filter(fn: (r) => r["_field"] == "frame")
            '''
        records = [record for table in self._get_query_api().query(query=query, org=link)
                   for record in table.records]

        # store frame only if not stored already
        if any(record.get_value() == tlm["frame"] for record in records):
            return False

        # make the timestamp unique: shift by 1 microsecond while another frame uses it
        used_times = {_as_utc(record.get_time()) for record in records}
        timestamp = _as_utc(timestamp)
        while timestamp in used_times:
            timestamp += timedelta(microseconds=1)

        tlm["processed"] = False
        tlm["invalid"] = False

        db_fields = {
            "measurement": RAW_MEASUREMENT,
            "time": timestamp,
            "tags": {"user": tlm.pop("user"), "application": tlm.pop("application")},
            "fields": tlm
        }

        self._get_write_api().write(satellite, link, db_fields)

        return True


    def save_processed_frame(self, satellite: str, link: str, measurement: str, timestamp, tags, fields):
        """Write frame to corresponding satellite table (if not already stored).
        Returns True if the frame was stored and False otherwise (if the frame is already stored).
        Also store the frame with processed = False."""

        #time_range_lower_bound = (timestamp - timedelta(seconds=1)).strftime(DATETIME_FORMAT_STRING)
        #time_range_upper_bound = (timestamp + timedelta(seconds=1)).strftime(DATETIME_FORMAT_STRING)

        # check if frame already exists
        #query = f'''from(bucket: "{satellite}")
        #    |> range(start: {time_range_lower_bound}, stop: {time_range_upper_bound})
        #    |> filter(fn: (r) => r._measurement == "raw")
        #    |> filter(fn: (r) => r["_field"] == "frame" and r["_value"] == "{tlm["frame"]}")
        #    '''
        # store frame only if not stored already
        #if len(self._get_query_api().query(query=query)) != 0:
        #    logger.info("Found!")
        #    return False

        #tlm["processed"] = False
        #tlm["invalid"] = False

        db_fields = {
            "measurement": measurement,
            "time": timestamp,
            "tags": tags,
            "fields": fields
        }

        self._get_write_api().write(satellite, link, db_fields)


    def mark_raw_frames_for_reprocessing(self, satellite: str, link: str, only_invalid: bool = False) -> int:
        """Mark raw frames as not processed (and not invalid), so the bucket processing decodes them again.
        With only_invalid, only the frames currently marked invalid are selected.
        Returns the number of frames marked."""
        query = f'''from(bucket: "{satellite}")
            |> range(start: 0, stop: now())
            |> filter(fn: (r) => r._measurement == "{RAW_MEASUREMENT}" and r._field == "invalid")'''
        if only_invalid:
            query += '\n            |> filter(fn: (r) => r._value == true)'

        points = []
        for table in self._get_query_api().query(query=query, org=link):
            for record in table.records:
                tags = {key: record.values.get(key) for key in ("user", "application")
                        if record.values.get(key) is not None}
                points.append({
                    "measurement": RAW_MEASUREMENT,
                    "time": record.get_time(),
                    "tags": tags,
                    "fields": {"processed": False, "invalid": False}
                })

        for i in range(0, len(points), 5000):
            self._get_write_api().write(satellite, link, points[i:i + 5000])

        return len(points)


    def update_raw_frame(self, satellite: str, link: str, timestamp: datetime, tlm: dict,
                         frame: str = None, user: str = None) -> bool:
        """Updates frame in corresponding satellite table (if already stored).
        Returns True if the frame was updated and False otherwise (if the frame was not found).
        If frame and/or user are given, only the matching record is updated. Several stations
        can receive a frame within the same 0.1 s window; without these filters the first
        record found was updated, which could be another station's frame.
        """
        time_range_start = (timestamp - timedelta(seconds=0.1)).strftime(DATETIME_FORMAT_STRING)
        time_range_stop = (timestamp + timedelta(seconds=0.1)).strftime(DATETIME_FORMAT_STRING)

        query = f'''from(bucket: "{satellite}")
            |> range(start: {time_range_start}, stop: {time_range_stop})
            |> filter(fn: (r) => r._measurement == "{RAW_MEASUREMENT}")
            |> pivot(rowKey:["_time"], columnKey: ["_field"], valueColumn: "_value")
            '''
        if frame is not None:
            query += f'|> filter(fn: (r) => r.frame == "{frame}")\n'
        if user is not None:
            query += f'|> filter(fn: (r) => r.user == "{user}")\n'

        # update frame only if already present
        frames = self._get_query_api().query(query=query, org=link)
        if len(frames) != 0:
            record = frames[0].records[0]

            db_fields = {
                "measurement": RAW_MEASUREMENT,
                "time": timestamp,
                "tags": {"user": record["user"], "application": record["application"]},
                "fields": tlm
            }

            self._get_write_api().write(satellite, link, db_fields)
            return True

        return False
