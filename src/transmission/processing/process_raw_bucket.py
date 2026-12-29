"""Script to store satellite telemetry frames"""
import time
import traceback
from transmission.processing.XTCEParser import SatParsers, XTCEException
from transmission.processing.influxdb_api import influxdb_api
from django_logger import logger


def parse_and_store_frame(parsers: SatParsers, db: influxdb_api, satellite: str, timestamp: str, frame: str,
        link: str) -> None:
    """Store parsed frame in influxdb"""

    parser = parsers.parsers[satellite]

    telemetry = parser.processTMFrame(bytes.fromhex(frame))

    if "frame" in telemetry:
        # group fields by status, so each group is written in one call
        # instead of one write per field
        fields_by_status = {}
        for field, value_and_status in telemetry.items():
            # skip frame field
            if field == "frame":
                continue

            value = value_and_status["value"]
            status = value_and_status["status"]
            # try to convert to float
            try:
                value = float(value)
            except ValueError:
                pass

            fields_by_status.setdefault(status, {})[field] = value

        for status, fields in fields_by_status.items():
            db.save_processed_frame(satellite, link, telemetry["frame"], timestamp, {"status": status}, fields)

def process_retrieved_frames(parsers: SatParsers, db: influxdb_api, satellite: str, link: str) -> int:
    """Parse frames, store the parsed form and mark the raw entry as processed.
    Return the total number of frames attempting to process and
    how many frames were successfully processed.
    Skip_processed=True will skip over the already processed frames."""

    frames_list = db.get_raw_frames_to_process(satellite, link)

    processed_frames_count = 0

    # process each frame
    for _, row in frames_list.iterrows():
        try:
            # store processed frame
            parse_and_store_frame(parsers, db, satellite, row["_time"], row["frame"], link)
            # mark raw frame as processed and valid
            db.update_raw_frame(satellite, link, row["_time"], {'processed': True, 'invalid': False},
                    frame=row["frame"], user=row.get("user"))
            processed_frames_count += 1

        except XTCEException as ex:
            logger.error("%s: frame processing error: %s (%s)", satellite, ex, row["frame"])
            logger.error(traceback.format_exc())
            # mark raw frame as processed and invalid
            db.update_raw_frame(satellite, link, row["_time"], {'processed': True, 'invalid': True},
                    frame=row["frame"], user=row.get("user"))

        # indeed a very broad exception, but it keeps the processor running in case of rogue frames
        except Exception as ex:       # pylint: disable=broad-except
            logger.error("%s: frame storage error: %s (%s)", satellite, ex, row["frame"])
            logger.error(traceback.format_exc())
            logger.info("Problematic frame: %s", row)
            logger.info(row)
            # mark raw frame as processed and invalid
            db.update_raw_frame(satellite, link, row["_time"], {'processed': True, 'invalid': True},
                    frame=row["frame"], user=row.get("user"))

    return processed_frames_count


def process_raw_bucket(satellite: str, link: str = None, all_frames: bool = False, failed: bool = False):
    """Bucket processing or reprocessing task.
    all_frames: decode every raw frame of the satellite again (e.g. after an XTCE fix).
    failed: decode again only the raw frames that are marked invalid.
    Reprocessing marks the selected raw frames as not processed; the loop below then decodes them."""
    # if link is None process both uplink and downlink, otherwise process only specified link

    total_processed_frames = 0
    iterations = 0

    parsers = SatParsers()
    db = influxdb_api()

    if all_frames or failed:
        for frame_link in ([link] if link in ["uplink", "downlink"] else ["uplink", "downlink"]):
            count = db.mark_raw_frames_for_reprocessing(satellite, frame_link, only_invalid=not all_frames)
            logger.info("%s %s: %d raw frames marked for reprocessing", satellite, frame_link, count)

    # once the last frame has been processed, maintain the task active for
    # at least 10 seconds while looking for more frames to process
    while iterations < 50:
        total_processed_frames = 0

        if link in ["uplink", "downlink"]:
            processed_frames_count = process_retrieved_frames(parsers, db, satellite, link)
            total_processed_frames += processed_frames_count
        else:
            processed_frames_count = process_retrieved_frames(parsers, db, satellite, "uplink")
            total_processed_frames += processed_frames_count
            processed_frames_count = process_retrieved_frames(parsers, db, satellite, "downlink")
            total_processed_frames += processed_frames_count

        # one more iteration
        iterations += 1

        if total_processed_frames != 0:
            # frames were processed in this iteration, reset the iteration counter
            iterations = 0
            logger.info("Processed %d frames", total_processed_frames)

        # maintain the thread alive and re-check if new frames have been received
        time.sleep(0.2)
