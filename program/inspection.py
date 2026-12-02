"""Incremental MetroPT inference. The DB checkpoint is the last committed sensor row."""
from itertools import islice
import json
import threading
import traceback

import torch

from cnn_model import MetroPTScorer
from inspection_scoring import process_rows
from config import HISTORY_START
from database import (
    INSERT_SQL, connect, finish_inspection, inspection_status, iter_replay_rows, store_scored_batch,
)

START = "2020-04-11 00:00:00"
BATCH = 1536


class Inspection:
    def __init__(self):
        self.thread = None
        self.stop_event = threading.Event()
        self.lock = threading.Lock()

    def start(self):
        with connect() as db:
            db.execute("BEGIN IMMEDIATE")
            target = db.execute("SELECT simulated_time FROM simulation_state WHERE id=1").fetchone()[0]
            db.execute("INSERT OR IGNORE INTO inspection_snapshots(as_of) VALUES (?)", (target,))
        self.start_pending()
        with connect() as db:
            return inspection_status(db)

    def start_pending(self):
        with self.lock:
            if self.thread and self.thread.is_alive():
                return
            with connect() as db:
                if not db.execute("SELECT 1 FROM inspection_snapshots WHERE completed=0 LIMIT 1").fetchone():
                    return
                db.execute("INSERT OR IGNORE INTO inspection_checkpoint(id) VALUES (1)")
                db.execute("""UPDATE inspection_checkpoint SET error=NULL,
                           phase=CASE history_ready WHEN 1 THEN 'scanning' ELSE 'importing' END WHERE id=1""")
            self.stop_event.clear()
            self.thread = threading.Thread(target=self.run, name="metropt-inspection", daemon=True)
            self.thread.start()

    def stop(self):
        with self.lock:
            self.stop_event.set()
            thread = self.thread
        if thread:
            thread.join()

    def run(self):
        try:
            torch.set_num_threads(min(4, torch.get_num_threads()))
            scorer = MetroPTScorer()
            while not self.stop_event.is_set():
                with self.lock, connect() as db:
                    pending = db.execute("""SELECT as_of FROM inspection_snapshots WHERE completed=0
                                         ORDER BY as_of LIMIT 1""").fetchone()
                    if not pending:
                        db.execute("UPDATE inspection_checkpoint SET phase='complete' WHERE id=1")
                        self.thread = None
                        return
                    ready = db.execute("SELECT history_ready FROM inspection_checkpoint WHERE id=1").fetchone()[0]
                target = pending[0]
                if not ready:
                    stream = iter_replay_rows(start=START, end=min(HISTORY_START, target))
                    for historical in iter(lambda: list(islice(stream, 4096)), []):
                        if self.stop_event.is_set():
                            return
                        with connect() as db:
                            db.executemany(INSERT_SQL, historical)
                    with connect() as db:
                        db.execute("UPDATE inspection_checkpoint SET history_ready=1, phase='scanning' WHERE id=1")
                while not self.stop_event.is_set() and self.advance(scorer, target):
                    pass
        except Exception as error:
            traceback.print_exc()
            with self.lock, connect() as db:
                db.execute("UPDATE inspection_checkpoint SET phase='error', error=? WHERE id=1", (str(error),))
                self.thread = None

    def advance(self, scorer, target):
        with connect() as db:
            cp = db.execute("SELECT * FROM inspection_checkpoint WHERE id=1").fetchone()
            rows = db.execute(f"""SELECT timestamp, {', '.join(scorer.channels)}, COMP FROM raw_sensor_data
                               WHERE timestamp >= ? AND timestamp > ? AND timestamp <= ?
                               ORDER BY timestamp LIMIT ?""", (START, cp['cursor'], target, BATCH)).fetchall()
            if not rows:
                finish_inspection(db, target)
                return False
            ctx = json.loads(cp['context'])
            readings = process_rows(scorer, rows, ctx)
            store_scored_batch(db, readings, ctx)
            return True
