"""Check the MCP boundary without a dashboard process, network or API key."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from mcp import Client

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "program"))
from report_mcp import create_server
from report_queries import ReportNotFound


class ReportMCPTest(unittest.IsolatedAsyncioTestCase):
    async def test_discovery_and_tool_contract(self):
        async with Client(create_server()) as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            self.assertEqual(set(tools), {"get_report_verdict", "get_report_comparison", "get_sensor_evidence"})
            self.assertEqual(set(tools["get_sensor_evidence"].input_schema["required"]), {"as_of", "event_id"})
            self.assertTrue(all(tool.annotations.read_only_hint for tool in tools.values()))
            expected = {"previous": None, "current": {"as_of": "test"}}
            with patch("report_tools.compare_previous_report", return_value=expected) as query:
                result = await client.call_tool("get_report_comparison", {"as_of": "test"})
                query.assert_called_once_with("test")
                self.assertFalse(result.is_error)
                self.assertEqual(result.structured_content, expected)
            with patch("report_tools.get_event_sensors", side_effect=ReportNotFound("없는 구간")):
                missing = await client.call_tool("get_sensor_evidence", {"as_of": "test", "event_id": "wrong"})
                self.assertTrue(missing.is_error)
