import json
import logging
import sys
import time
import argparse
import datetime as dt
from logging.handlers import RotatingFileHandler
from pathlib import Path
from extract import extract_and_save
from transform import flatten_events
from load import DEFAULT_LOOKBACK_DAYS, init_db, get_updated_after, start_run, upsert_events, finish_run


DB_PATH = "earthquakes.db"
LOG_DIR = Path("logs")

logger = logging.getLogger(__name__)


def setup_logging():
    LOG_DIR.mkdir(exist_ok=True)

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"
    )
    formatter.converter = time.gmtime  # timestamps in UTC, like the data

    console_handler = logging.StreamHandler(sys.stdout)
    file_handler = RotatingFileHandler(
        LOG_DIR / "pipeline.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    for handler in (console_handler, file_handler):
        handler.setFormatter(formatter)

    logging.basicConfig(level=logging.INFO, handlers=[console_handler, file_handler])



def build_raw_filename(run_id):
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"events_run{run_id:04d}_{ts}.geojson"



def parse_args():
    parser = argparse.ArgumentParser(description="USGS earthquakes ETL pipeline")
    parser.add_argument("--min-magnitude", type=float, default=2.5,
                        help="minimum magnitude of the events to download (default: %(default)s)")
    parser.add_argument("--lookback-days", type=int, default=DEFAULT_LOOKBACK_DAYS,
                        help="days to look back on the first run (default: %(default)s)")
    parser.add_argument("--db-path", default=DB_PATH,
                        help="SQLite database file (default: %(default)s)")
    return parser.parse_args()


def main(args):
    setup_logging()
    conn = init_db(args.db_path)
    try:
        updated_after = get_updated_after(conn, lookback_days=args.lookback_days)
        run_id = start_run(conn, updated_after)
        logger.info("Run %d started (updatedafter=%s)", run_id, updated_after)

        try:
            params = {
                "format": "geojson", 
                "updatedafter" : updated_after, 
                "minmagnitude": args.min_magnitude, 
                "limit": 20000}
            file_name = build_raw_filename(run_id)
            text = extract_and_save(params, file_name)
            rows = flatten_events(json.loads(text))
            logger.info("Transformed %d events", len(rows))

            counts = upsert_events(conn, rows)
            finish_run(conn, run_id, "success", counts)
            logger.info("Run %d finished: %s", run_id, counts)
        except Exception as exc:
            logger.exception("Run %d failed", run_id)
            finish_run(conn, run_id, "failed", error=str(exc))
            raise
    finally:
        conn.close()



if __name__ == "__main__":
    main(parse_args())