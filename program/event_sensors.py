"""Read raw sensor measurements within the selected inspection's saved event bounds."""
import json
from contextlib import closing
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from config import GRAPHDB_REPOSITORY, INSPECTION_CHANNELS, PROJECT_ROOT
from database import connect
from sensor_reference import PHASE_CAP_SECONDS, compare_readings


class CatalogUnavailable(Exception):
    pass


def sensor_metadata():
    query = (PROJECT_ROOT / "graphdb" / "channels.rq").read_text(encoding="utf-8")
    request = Request(GRAPHDB_REPOSITORY, data=urlencode({"query": query}).encode(),
                      headers={"Accept": "application/sparql-results+json"})
    try:
        with urlopen(request, timeout=4) as response:
            rows = json.load(response)["results"]["bindings"]
        by_column = {}
        for row in rows:
            column = row["column"]["value"]
            if column in INSPECTION_CHANNELS and row["table"]["value"] == "raw_sensor_data":
                by_column[column] = {"column": column, "label": row["meaning"]["value"],
                                     "unit": row["unit"]["value"]}
        return [by_column[column] for column in INSPECTION_CHANNELS]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise CatalogUnavailable("GraphDB에서 네 센서의 정보를 읽을 수 없습니다. "
                                 "metropt3 저장소를 확인한 뒤 구간을 다시 눌러 주세요.") from error


def get_event_sensors(as_of, event_id):
    with closing(connect()) as db:
        db.execute("BEGIN")
        event = db.execute("""
            SELECT e.start_time, s.confirmed_until
            FROM inspection_event_snapshots s JOIN inspection_events e USING(event_id)
            JOIN inspection_snapshots i USING(as_of)
            WHERE s.as_of=? AND s.event_id=? AND i.completed=1
              AND e.kind='score_above_threshold' AND s.confirmed_until<=s.as_of
        """, (as_of, event_id)).fetchone()
        if event is None:
            raise KeyError(event_id)
        columns = ", ".join(INSPECTION_CHANNELS)
        rows = db.execute(f"""SELECT timestamp, {columns}, COMP, DV_eletric FROM raw_sensor_data
                              WHERE timestamp BETWEEN datetime(?, ?) AND ? ORDER BY timestamp""",
                          (event["start_time"], f"-{PHASE_CAP_SECONDS + 15} seconds", event["confirmed_until"]))
        history = [dict(row) for row in rows]
    readings = [{key: row[key] for key in ("timestamp", *INSPECTION_CHANNELS)}
                for row in history if row["timestamp"] >= event["start_time"]]
    return {"as_of": as_of, "event_id": event_id, **dict(event),
            "channels": sensor_metadata(), "readings": readings,
            "reference": compare_readings(history, event["start_time"])}
