"""Event identity and as-of evidence through the production SQLite finish path."""
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "program"))
import database as db
from event_sensors import get_event_sensors


def stamp(seconds):
    return str(datetime.fromisoformat(db.REPLAY_START) + timedelta(seconds=seconds))


class InspectionEventsTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        patcher = patch.object(db, "DB_FILE", Path(temp.name) / "events.sqlite")
        patcher.start()
        self.addCleanup(patcher.stop)
        connect = db.connect

        @contextmanager
        def test_connection():
            with closing(connect()) as conn, conn:
                yield conn

        connection_patch = patch.object(db, "connect", test_connection)
        connection_patch.start()
        self.addCleanup(connection_patch.stop)
        db.prepare_database([])

    def reading(self, sec, score, comp=False, samples=60):
        with db.connect() as conn:
            conn.execute(db.INSERT_SQL, (sec, stamp(sec), *([0] * len(db.SENSOR_COLUMNS))))
            level = '주의' if comp else ('정상' if score is not None else None)
            conn.execute('INSERT INTO inspection_readings VALUES (?,?,?,?,?,?,?)',
                         (stamp(sec), samples, score, score, stamp(sec), comp, level))

    def finish(self, sec):
        with db.connect() as conn:
            conn.execute("INSERT OR IGNORE INTO inspection_snapshots(as_of) VALUES (?)", (stamp(sec),))
            db.finish_inspection(conn, stamp(sec))

    def events(self, sec):
        return db.get_inspection_report(stamp(sec))['event_snapshots']

    def test_same_event_across_inspections_and_restart(self):
        self.reading(0, 79)
        self.reading(10, 80)
        self.reading(20, 82)
        self.finish(24)
        first, = self.events(24)
        self.assertEqual((first['duration_seconds'], first['end_reason']), (10, 'last_observation'))
        self.finish(26)  # No observation since the previous inspection.
        self.assertEqual(self.events(26), [first])
        db.prepare_database([])
        self.reading(30, 90)
        self.finish(32)
        self.reading(40, 79)
        self.reading(50, 81)
        self.finish(52)
        self.finish(52)
        middle, = self.events(32)
        closed, new = self.events(52)
        self.assertEqual([middle['event_id'], closed['event_id']], [first['event_id']] * 2)
        self.assertEqual((middle['duration_seconds'], closed['duration_seconds']), (20, 30))
        self.assertEqual((closed['confirmed_until'], closed['end_reason']), (stamp(40), 'ended'))
        self.assertNotEqual(new['event_id'], closed['event_id'])
        self.assertEqual(self.events(24), [first])
        with db.connect() as conn:
            self.assertEqual(conn.execute('SELECT count(*) FROM inspection_events').fetchone()[0], 2)
            self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(), [])

    @patch("event_sensors.sensor_metadata", return_value=[])
    def test_sensor_readings_stop_at_the_selected_inspections_confirmation(self, _metadata):
        self.reading(0, 79)
        self.reading(10, 81)
        self.finish(15)
        first, = self.events(15)
        self.reading(20, 83)
        self.reading(30, 78)
        self.reading(40, 81)
        self.finish(45)
        closed, later = self.events(45)
        self.assertEqual(closed["event_id"], first["event_id"])
        for inspection, expected in [(45, [10, 20, 30]), (15, [10])]:
            detail = get_event_sensors(stamp(inspection), first["event_id"])
            self.assertEqual([r["timestamp"] for r in detail["readings"]], list(map(stamp, expected)))
            self.assertEqual(detail["confirmed_until"], stamp(expected[-1]))
            self.assertEqual(set(detail["readings"][0]), {"timestamp", *db.INSPECTION_CHANNELS})
        with self.assertRaises(KeyError):
            get_event_sensors(stamp(15), later["event_id"])

    def test_gap_comp_and_overlapping_schedule(self):
        self.reading(0, 81, True)
        self.reading(10, 82, True)
        self.finish(12)
        first = self.events(12)
        self.assertEqual({e['kind'] for e in first}, {'score_above_threshold', 'comp_check'})
        self.reading(80, None, samples=1)
        self.reading(90, 20, True)
        with db.connect() as conn:
            conn.execute("INSERT INTO inspection_snapshots(as_of) VALUES (?)", (stamp(94),))
            conn.execute("INSERT INTO scheduled_inspections VALUES (?,?)", (stamp(94), stamp(5)))
        self.finish(94)
        events = self.events(94)
        self.assertEqual(len(events), 3)
        closed = [e for e in events if e['end_reason'] == 'gap']
        self.assertEqual({e['event_id'] for e in closed}, {e['event_id'] for e in first})
        self.assertTrue(all(e['duration_seconds'] == 10 and e['confirmed_until'] == stamp(10)
                            for e in closed))
        self.assertEqual(self.events(12), first)
        db.prepare_database([], reset=True)
        with db.connect() as conn:
            for table in ('inspection_events', 'inspection_event_snapshots', 'inspection_event_batches'):
                self.assertEqual(conn.execute(f'SELECT count(*) FROM {table}').fetchone()[0], 0)

    def test_atomic_completion_and_retry(self):
        self.reading(0, 81)
        with db.connect() as conn:
            conn.execute("INSERT INTO inspection_snapshots(as_of) VALUES (?)", (stamp(5),))
            conn.execute("""CREATE TRIGGER simulate_failure BEFORE INSERT ON inspection_event_snapshots
                            BEGIN SELECT RAISE(ABORT, 'injected failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.finish(5)
        with db.connect() as conn:
            self.assertEqual(conn.execute("SELECT completed FROM inspection_snapshots").fetchone()[0], 0)
            self.assertEqual(conn.execute("SELECT count(*) FROM inspection_events").fetchone()[0], 0)
            conn.execute("DROP TRIGGER simulate_failure")
        self.finish(5)
        self.assertEqual(len(self.events(5)), 1)
