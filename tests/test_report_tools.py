from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "program"))
import report_tools
from langchain_core.tools import ToolException


class ReportToolsTest(unittest.TestCase):
    def test_verdict_uses_selected_period_and_includes_entry_evidence(self):
        ts = "2020-05-30 09:20:00"
        report = {"as_of": ts, "period_start": "2020-05-30 08:50:00", "period_level": "주의",
                  "result": {"level": "정상"}, "above_80_runs": [], "rules": {"comp_bonus": 10},
                  "alerts": [{"level": "주의"}], "evidence": [{"comp_check": True, "score": None}]}
        with patch.object(report_tools, "get_inspection_report", return_value=report) as get:
            result = report_tools.get_report_verdict.invoke({"as_of": ts})
        get.assert_called_once_with(ts)
        self.assertEqual((result["period_level"], result["last_observation"]["level"]), ("주의", "정상"))
        self.assertEqual(result["evidence"], report["evidence"])
        self.assertEqual(set(report_tools.report_tools_node.tools_by_name),
                         {"get_report_verdict", "get_report_comparison", "get_sensor_evidence"})

    def test_empty_or_missing_report_cannot_fall_back_to_latest(self):
        with patch.object(report_tools, "get_inspection_report", return_value={"times": []}) as read:
            with self.assertRaises(ToolException):
                report_tools.get_report_verdict.invoke({"as_of": ""})
            read.assert_not_called()
            with self.assertRaises(ToolException):
                report_tools.get_report_verdict.invoke({"as_of": "2020-05-30 09:50:00"})
