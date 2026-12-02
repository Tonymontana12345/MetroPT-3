"""Regression checks for state carried between batches and inspection periods."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "program"))
from inspection_intervals import summarize_interval
from inspection_scoring import process_rows
from score_rules import ALARM_SECONDS, ALARM_THRESHOLD, WATCH_SECONDS, WATCH_THRESHOLD, update_score_timers


class FixedScorer:
    window_size = 60
    stride = 6
    max_gap_seconds = 15

    def score_windows(self, windows):
        return np.full(len(windows), 85.0)


class InspectionRulesTest(unittest.TestCase):
    def test_resume_between_windows_and_after_gap(self):
        origin = datetime(2020, 5, 30, 9)
        rows = []
        for index in range(165):
            seconds = index * 10 + (60 if index >= 100 else 0)
            rows.append((str(origin + timedelta(seconds=seconds)), 2., 3., 4., 5., index % 2))

        expected_state = {}
        expected = process_rows(FixedScorer(), rows, expected_state)
        state, resumed = {}, []
        for start, end in [(0, 59), (59, 99), (99, 116), (116, 165)]:
            state = json.loads(json.dumps(state))
            resumed.extend(process_rows(FixedScorer(), rows[start:end], state))
        self.assertEqual((resumed, state), (expected, expected_state))
        self.assertIsNone(resumed[58][2])
        self.assertEqual(resumed[59][2], 85.)
        self.assertEqual(resumed[61][3], 95.)
        self.assertEqual(resumed[100][1:4], (1, None, None))

    def test_timer_boundaries_need_a_new_score(self):
        ctx = {}
        update_score_timers(ctx, ALARM_THRESHOLD, 0, True)
        update_score_timers(ctx, ALARM_THRESHOLD, WATCH_SECONDS, False)
        self.assertFalse(ctx.get("watch", False))
        update_score_timers(ctx, ALARM_THRESHOLD, WATCH_SECONDS, True)
        self.assertTrue(ctx["watch"])
        update_score_timers(ctx, ALARM_THRESHOLD, ALARM_SECONDS, True)
        self.assertFalse(ctx.get("alarm", False))
        update_score_timers(ctx, ALARM_THRESHOLD, ALARM_SECONDS + 1, True)
        self.assertTrue(ctx["alarm"])

    def test_verdict_and_report_share_the_same_runs(self):
        start = "2020-05-30 09:00:00"
        rows = [(f"2020-05-30 09:00:{i * 10:02d}", value, value, "정상", 60)
                for i, value in enumerate([WATCH_THRESHOLD, 0, WATCH_THRESHOLD, 0, WATCH_THRESHOLD])]
        report = summarize_interval(rows, None, start, include_series=True)
        verdict = summarize_interval(rows, None, start, include_series=False)
        self.assertEqual(verdict["series"], [])
        self.assertEqual(report | {"series": []}, verdict)
        self.assertEqual(verdict["period_level"], "관찰")
