import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

from mcp import Client, StdioServerParameters, stdio_client  # noqa: E402

import run_mcp  # noqa: E402
from generate_data import DEFAULT_DB, generate  # noqa: E402
from triage.tools import Records  # noqa: E402
from triage.validation import RECORD_LOOKUPS  # noqa: E402

SCRIPT = ROOT / "scripts" / "run_mcp.py"
AT = "2026-11-12T18:40"
CALLS = (("get_asset_topology", {"meter_id": "MTR-48213"}),
         ("get_asset_topology", {"account_id": "ACC-40218"}),
         ("query_outage_records", {"transformer_id": "TX-221"}),
         ("get_meter_telemetry", {"meter_id": "MTR-48213"}),
         ("get_work_orders", {"transformer_id": "TX-221"}))
BAD_CALLS = (("get_meter_telemetry", {"meter_id": "MTR-48213", "limit": 5}, "invalid_arguments"),
             ("get_meter_telemetry", {}, "invalid_arguments"),
             ("get_meter_telemetry", {"meter_id": "48213"}, "invalid_arguments"),
             ("get_asset_topology", {"meter_id": "MTR-48213", "account_id": "ACC-40218"},
              "invalid_arguments"),
             ("get_meter_telemetry", {"meter_id": "MTR-00000"}, "not_found"),
             ("retrieve_documents", {"query": "E-04"}, "unknown_tool"),
             ("propose_work_order", {"action": "none", "priority": "P3", "reason": "x"},
              "unknown_tool"))


class SessionTest(unittest.IsolatedAsyncioTestCase):
    """A real client that starts the server as a subprocess, from another directory."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = generate(Path(cls.tmp.name) / "ops.db")
        cls.args = [str(SCRIPT), "--reported-at", AT, "--db", str(cls.db)]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @contextlib.asynccontextmanager
    async def client(self):
        server = StdioServerParameters(command=sys.executable, args=self.args, cwd=self.tmp.name)
        with open(Path(self.tmp.name) / "server.log", "w") as log:
            async with Client(stdio_client(server, errlog=log)) as client:
                yield client

    async def test_lists_only_the_four_lookups(self):
        async with self.client() as client:
            tools = (await client.list_tools()).tools
        self.assertEqual([t.name for t in tools], list(RECORD_LOOKUPS))
        for tool in tools:
            self.assertNotIn("reported_at", tool.input_schema["properties"])

    async def test_each_call_returns_what_records_returns(self):
        records = Records(self.db, AT)
        async with self.client() as client:
            for name, arguments in CALLS:
                with self.subTest(name, **arguments):
                    result = await client.call_tool(name, arguments)
                    self.assertFalse(result.is_error)
                    self.assertEqual(json.loads(result.content[0].text),
                                     getattr(records, name)(**arguments))

    async def test_bad_calls_are_errors(self):
        async with self.client() as client:
            for name, arguments, code in BAD_CALLS:
                with self.subTest(name, **arguments):
                    result = await client.call_tool(name, arguments)
                    self.assertTrue(result.is_error)
                    self.assertEqual(json.loads(result.content[0].text)["error"], code)

    def test_stdout_holds_only_protocol_messages(self):
        sent = [{"jsonrpc": "2.0", "id": 1, "method": "initialize",
                 "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                            "clientInfo": {"name": "test", "version": "0"}}},
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                 "params": {"name": CALLS[0][0], "arguments": CALLS[0][1]}}]
        server = subprocess.Popen([sys.executable, *self.args], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  text=True, encoding="utf-8")
        with server:
            try:
                server.stdin.write("".join(json.dumps(m) + "\n" for m in sent))
                server.stdin.flush()
                replies = [server.stdout.readline(), server.stdout.readline()]
                rest, _ = server.communicate(timeout=30)
            finally:
                server.kill()
        messages = [json.loads(line) for line in replies + rest.splitlines()]
        self.assertEqual([m["id"] for m in messages], [1, 2])
        self.assertTrue(all(m["jsonrpc"] == "2.0" for m in messages))


class StartTest(unittest.TestCase):
    def rejected(self, *argv):
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors), self.assertRaises(SystemExit):
            run_mcp.parse(list(argv))
        return errors.getvalue()

    def test_report_time_is_required_and_checked(self):
        self.assertIn("--reported-at", self.rejected())
        for text in ("18:40", "2026-11-12", "2026-11-12T18:40+05:30"):
            with self.subTest(text):
                self.assertIn("must look like", self.rejected("--reported-at", text))

    def test_missing_database_stops_the_server(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "none.db"
            self.assertIn("is missing", self.rejected("--reported-at", AT, "--db", str(path)))
            self.assertFalse(path.exists())

    def test_default_database_does_not_depend_on_the_working_directory(self):
        self.assertTrue(DEFAULT_DB.is_absolute())
        self.assertEqual(DEFAULT_DB, ROOT / "generated" / "ops.db")


if __name__ == "__main__":
    unittest.main()
