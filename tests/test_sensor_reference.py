from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "program"))
import sensor_reference as ref


def row(time, comp, dv, value=1):
    return {"timestamp": "2020-05-30 " + time, "COMP": comp, "DV_eletric": dv,
            **dict.fromkeys(ref.INSPECTION_CHANNELS, value)}


class ReferenceTest(unittest.TestCase):
    def test_oil_exceedances_use_observed_spans_and_each_rows_limit(self):
        groups = {state: {"samples": 120, "limits": {"Oil_temperature": [0, high]}}
                  for state, high in [("1/0", 2), ("0/1", 4)]}
        rows = [row("09:00:00", 1, 0, 7),  # before the event
                row("09:00:10", 1, 0, 3), row("09:00:25", 0, 1, 6),
                row("09:00:35", 0, 1, 4),  # equal, so ends the first run
                row("09:00:45", 1, 0, 5), row("09:01:01", 1, 0, 5),
                row("09:01:10", 0, 0, 5),  # missing state reference
                row("09:01:20", 1, 0, 3), row("09:01:30", 1, 0, 4)]
        with patch.object(ref, "reference_groups", return_value=(groups, {})), patch.object(ref, "DATA_FILE", Path(__file__)):
            result = ref.compare_readings(rows, rows[1]["timestamp"])
        spans = result["oil_above_runs"]
        self.assertEqual(spans["count"], 4)
        self.assertEqual(spans["longest_observed_seconds"], 15)
        self.assertEqual([(r["samples"], r["observed_seconds"], r["max_above"], r["end_reason"])
                          for r in spans["runs"]],
                         [(2, 15, 2, "within_limit"), (1, None, 3, "gap"),
                          (1, None, 3, "no_reference"), (2, 10, 2, "last_observation")])
        self.assertEqual(spans["runs"][0]["start"], rows[1]["timestamp"])
        self.assertEqual(spans["runs"][-1]["last_above"], rows[-1]["timestamp"])
        self.assertEqual(result["summary"]["Oil_temperature"]["above"], 6)

    def test_oil_single_exceedance_and_no_exceedance(self):
        ts = "2020-05-30 09:00:00"
        self.assertIsNone(ref.oil_above_runs([(ts, 1)])["longest_observed_seconds"])
        self.assertEqual(ref.oil_above_runs([(ts, None), ("2020-05-30 09:00:10", 0)]),
                         {"count": 0, "longest_observed_seconds": None, "runs": []})

    def test_transition_clock_and_gap(self):
        rows = [row("09:19:00", 0, 1), row("09:19:10", 1, 0), row("09:19:20", 1, 0),
                row("09:20:00", 1, 0)]
        self.assertEqual([phase for _, phase in ref.operating_phases(rows)],
                         [None, "1/0/0", "1/0/0", None])

    def test_fixed_limits_include_edges_and_ignore_time_since_switch(self):
        groups = {"1/0": {"samples": 120, "limits": dict.fromkeys(ref.INSPECTION_CHANNELS, [1, 2])}}
        history = [row("09:00:00", 0, 1), row("09:00:10", 1, 0, 0),
                   row("09:00:20", 1, 0, 1), row("09:00:30", 1, 0, 2),
                   row("09:00:40", 1, 0, 2.5), row("09:01:30", 1, 0, 4)]
        with patch.object(ref, "reference_groups", return_value=(groups, {})), patch.object(ref, "DATA_FILE", Path(__file__)):
            result = ref.compare_readings(history, history[1]["timestamp"])
        self.assertEqual(result["summary"]["TP2"], {"above": 2, "below": 1,
                         "max_above": 2, "max_below": 1, "compared": 5})
        self.assertEqual(result["groups"]["1/0/?"]["median"], {})

    def test_april_bounds_pool_all_minutes_but_medians_follow_the_phase(self):
        from datetime import datetime, timedelta
        import csv

        with TemporaryDirectory() as directory:
            path = Path(directory) / "sensors.csv"
            fields = ["", *ref.INSERT_COLUMNS[1:]]
            with path.open("w", newline="") as file:
                writer = csv.DictWriter(file, fieldnames=fields)
                writer.writeheader()
                for i in range(122):
                    record = dict.fromkeys(fields, 0)
                    time = datetime(2020, 4, 1) + timedelta(seconds=i)
                    record.update({"": i, "timestamp": str(time), "COMP": int(i > 0),
                                   "DV_eletric": int(i == 0), "Oil_temperature": 50 if i <= 60 else 70})
                    writer.writerow(record)
            with patch.object(ref, "MIN_SAMPLES", 5):
                states, trends = ref.reference_groups(path, path.stat().st_mtime_ns)
            self.assertEqual(states["1/0"]["samples"], 121)
            self.assertEqual(states["1/0"]["limits"]["Oil_temperature"], [50, 70])
            self.assertEqual(trends["1/0/0"]["Oil_temperature"], 50)
            self.assertEqual(trends["1/0/1"]["Oil_temperature"], 70)
            self.assertNotIn("1/0/2", trends)
