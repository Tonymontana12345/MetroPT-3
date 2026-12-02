"""Exercise both provider protocols and the report graph without a paid request."""
from dataclasses import replace
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "program"))
import llm_settings
import report_graph
from report_questions import QUESTIONS, sensor_range_answer
from report_llm import ModelError, generate_text


class ReportChatTest(unittest.TestCase):
    def test_settings_select_the_provider_for_both_calls(self):
        scope = {"as_of": "2020-05-30 09:20:00", "event_id": None, "question": "점검 결과는?"}
        report = {**scope, "period_start": "2020-05-30 08:50:00", "period_level": "관찰",
                  "above_80_count": 3, "rules": {"observe_runs": 3}, "evidence": []}
        with TemporaryDirectory() as directory, patch.object(llm_settings, "SETTINGS_FILE", Path(directory) / ".env"):
            for provider in ("OpenAI", "Anthropic"):
                with self.subTest(provider=provider):
                    public = llm_settings.save_settings({"provider": provider, "model": "test-model", "api_key": "test-secret"})
                    self.assertNotIn("test-secret", str(public))
                    requests = []

                    def reply(request, timeout):
                        payload = json.loads(request.data)
                        self.assertNotIn("test-secret", str(payload))
                        self.assertEqual(payload["model"], "test-model")
                        text = "verdict" if not requests else "3회 기준으로 관찰입니다."
                        requests.append(payload)
                        if provider == "OpenAI":
                            self.assertEqual(request.full_url, "https://api.openai.com/v1/responses")
                            self.assertEqual(request.get_header("Authorization"), "Bearer test-secret")
                            body = {"status": "completed", "output": [{"type": "message", "content": [
                                {"type": "output_text", "text": text}]}]}
                        else:
                            self.assertEqual(request.full_url, "https://api.anthropic.com/v1/messages")
                            self.assertEqual(request.get_header("X-api-key"), "test-secret")
                            body = {"stop_reason": "end_turn", "content": [{"type": "text", "text": text}]}
                        return BytesIO(json.dumps(body).encode())

                    with patch("report_llm.urlopen", side_effect=reply), patch("report_tools.get_inspection_report", return_value={
                        **report, "result": {}, "alerts": [], "above_80_runs": [{}, {}, {}]}) as tool:
                        result = report_graph.report_graph.invoke(scope, context=llm_settings.read_model_settings())
                    tool.assert_called_once_with(scope["as_of"])
                    self.assertEqual((len(requests), result["status"], result["answer"]), (2, "answered", "3회 기준으로 관찰입니다."))
                    self.assertNotIn("above_80_count", str(requests[0]))
                    self.assertIn("above_80_count", str(requests[1]))

    def test_compare_uses_report_scope_even_if_an_event_is_selected(self):
        facts = {"previous": {"as_of": "09:20"}, "current": {"as_of": "09:50"}, "new_count": 3}
        for event in (None, "selected"):
            with patch("report_graph.generate_text", side_effect=["compare", "비교 답변"]) as model, patch(
                    "report_tools.compare_previous_report", return_value=facts) as read:
                result = report_graph.report_graph.invoke({"question": "지난 점검과 차이는?", "as_of": "09:50", "event_id": event})
            read.assert_called_once_with("09:50")
            self.assertEqual(model.call_args.args[-1]["facts"], facts)
            self.assertEqual(result["source"], "직전 점검 비교 · 09:20")

    def test_event_selection_and_unsupported_questions_skip_lookup(self):
        for intent, status in [("oil", "needs_event"), ("sensors", "needs_event"), ("other", "unsupported")]:
            with patch("report_graph.generate_text", return_value=intent) as model, patch("report_tools.get_event_sensors") as read:
                result = report_graph.report_graph.invoke({"question": "질문", "as_of": "보고서", "event_id": None})
            self.assertEqual(result["status"], status)
            model.assert_called_once()
            read.assert_not_called()

    def test_oil_tool_is_scoped_and_only_summary_leaves_server(self):
        run = {"start": "13:56:42", "last_above": "13:58:51", "max_above": 2.625, "observed_seconds": 129}
        stats = {"compared": 14, "above": 14}
        sensor = {"as_of": "report", "event_id": "event", "start_time": "start", "confirmed_until": "end",
                  "readings": [{"raw": 123}], "channels": [{"column": "Oil_temperature", "unit": "°C"}],
                  "reference": {"start": "04-01", "end": "04-10", "percentiles": [2.5, 97.5],
                                "method": "fixed_valve_state", "message": None, "summary": {"Oil_temperature": stats},
                                "oil_above_runs": {"runs": [run]}}}
        with patch("report_graph.generate_text", side_effect=["oil", "답변"]) as model, patch(
                "report_tools.get_event_sensors", return_value=sensor) as read:
            result = report_graph.report_graph.invoke({"question": "질문", "as_of": "report", "event_id": "event"})
        read.assert_called_once_with("report", "event")
        facts = model.call_args.args[-1]["facts"]
        self.assertNotIn("readings", facts)
        self.assertEqual(facts["peak_run"], run)
        self.assertEqual(result["status"], "answered")

    def test_sensor_answer_includes_every_chart_channel_and_excursion(self):
        event = "EV-SCORE-20200603T132934"
        stamp = "2020-06-03 13:32:23"
        channels = {"TP2": "bar", "Motor_current": "A", "Oil_temperature": "°C", "DV_pressure": "bar"}
        summary = {name: dict(compared=13, above=0, below=0, max_above=0, max_below=0) for name in channels}
        summary["Motor_current"].update(below=1, max_below=0.0025)
        summary["DV_pressure"].update(above=12, max_above=0.004)
        sensor = {"as_of": stamp, "event_id": event, "start_time": "13:29:34", "confirmed_until": "13:31:32",
                  "readings": [{}] * 13, "channels": [dict(column=k, label=k, unit=v) for k, v in channels.items()],
                  "reference": {"start": "04-01", "end": "04-10", "percentiles": [2.5, 97.5],
                                "method": "fixed_valve_state", "message": None, "summary": summary}}
        with patch("report_graph.generate_text", return_value="sensors") as model, patch(
                "report_tools.get_event_sensors", return_value=sensor) as read:
            result = report_graph.report_graph.invoke({"question": "평소 범위를 벗어난 센서는?", "as_of": stamp, "event_id": event})
        read.assert_called_once_with(stamp, event)
        model.assert_called_once()
        for expected in ("센서는 2개", "(DV_pressure) — 비교 13건 중 상한 초과 12건 (최대 +0.004 bar)",
                         "(Motor_current) — 비교 13건 중 하한 미달 1건 (최대 −0.0025 A)",
                         "(TP2) — 비교 13건 중 이탈 0건", "(Oil_temperature) — 비교 13건 중 이탈 0건"):
            self.assertIn(expected, result["answer"])

    def test_missing_reference_is_not_a_normal_observation(self):
        facts = {"sensors": [dict(label="압력", column="TP2", above=0, below=0, compared=0)],
                 "reference_message": None}
        self.assertIn("비교할 수 있는 관측이 없습니다", sensor_range_answer(facts))

    def test_registered_question_supplies_routing_tool_scope_renderer_and_source(self):
        definition = replace(QUESTIONS["compare"], title="시험 질문", description="현재 보고서로 시험",
                             render=lambda facts: facts["current"]["as_of"])
        with patch.dict(QUESTIONS, {"extra": definition}), patch("report_graph.generate_text", return_value="extra") as llm, patch(
                "report_tools.compare_previous_report", return_value={"current": {"as_of": "09:50"}, "previous": None}) as query:
            result = report_graph.report_graph.invoke({"question": "시험", "as_of": "09:50", "event_id": "selected"})
        self.assertIn("extra: 현재 보고서로 시험", llm.call_args.args[1])
        query.assert_called_once_with("09:50")
        self.assertEqual((result["answer"], result["source_event_id"]), ("09:50", None))
        llm.assert_called_once()

    def test_authentication_error_does_not_return_provider_body(self):
        error = HTTPError("https://example.org", 401, "bad", {}, BytesIO(b"test-secret"))
        with patch("report_llm.urlopen", side_effect=error), self.assertRaises(ModelError) as caught:
            generate_text(llm_settings.ModelSettings("Anthropic", "model", "test-secret"), "system", "hi")
        self.assertIn("401", str(caught.exception))
        self.assertNotIn("test-secret", str(caught.exception))
