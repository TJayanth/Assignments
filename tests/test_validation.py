import inspect
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

from generate_data import generate, load_cases  # noqa: E402
from triage.actions import Proposals  # noqa: E402
from triage.retrieval import DocumentIndex  # noqa: E402
from triage.tools import Records  # noqa: E402
from triage.validation import TOOLS, Validator, schemas  # noqa: E402

SPEC = load_cases()
CASES = {c["case_id"]: c for c in SPEC["cases"]}


class NoRecords:
    """Fails the test if a rejected call reaches a lookup."""

    def __getattr__(self, name):
        raise AssertionError(f"{name} was run")


def validator_for(case):
    return Validator(case["input"]["report_text"], case["input"]["account_id"])


class RejectionTest(unittest.TestCase):
    def setUp(self):
        self.validator = Validator("Power is off at MTR-48213.")

    def assert_rejected(self, error, name, arguments):
        result = self.validator.call(NoRecords(), name, arguments)
        self.assertEqual((result["ok"], result["error"]), (False, error), result)
        self.assertLess(len(result["message"]), 250)

    def test_only_the_listed_tools_run(self):
        for name in ("delete_records", "_query", "__init__", "", None, ["get_work_orders"]):
            self.assert_rejected("unknown_tool", name, {})

    def test_unknown_argument(self):
        self.assert_rejected("invalid_arguments", "get_meter_telemetry",
                             {"meter_id": "MTR-48213", "toolbench_rapidapi_key": "x"})
        self.assert_rejected("invalid_arguments", "get_meter_telemetry",
                             {"meter_id": "MTR-48213", "x" * 5000: None})

    def test_missing_or_badly_typed_arguments(self):
        for arguments in ({}, {"meter_id": None}, {"meter_id": 48213}, {"meter_id": ["MTR-48213"]},
                          {"meter_id": "48213"}, {"meter_id": "MTR-48213 OR 1=1"},
                          {"meter_id": "mtr-48213"}, {"meter_id": "M" * 5000},
                          "MTR-48213", None):
            self.assert_rejected("invalid_arguments", "get_meter_telemetry", arguments)

    def test_wrong_kind_of_id(self):
        self.assert_rejected("invalid_arguments", "query_outage_records",
                             {"transformer_id": "F-17"})

    def test_topology_takes_exactly_one_id(self):
        for arguments in ({}, {"meter_id": "MTR-48213", "account_id": "ACC-40218"}):
            self.assert_rejected("invalid_arguments", "get_asset_topology", arguments)

    def test_query_must_be_short_text(self):
        for arguments in ({}, {"query": "  "}, {"query": 4}, {"query": "x" * 201}):
            self.assert_rejected("invalid_arguments", "retrieve_documents", arguments)

    def test_ids_in_a_document_are_not_evidence(self):
        class Documents:
            def retrieve_documents(self, query):
                return {"ok": True, "passages": [{"text": "for example MTR-12345"}]}

        self.validator.call(Documents(), "retrieve_documents", {"query": "example"})
        self.assertEqual(self.validator.known_ids, {"MTR-48213"})

    def test_invented_ids(self):
        self.assert_rejected("id_not_seen", "get_meter_telemetry", {"meter_id": "MTR-12345"})
        self.assert_rejected("id_not_seen", "query_outage_records", {"transformer_id": "TX-221"})


class LookupTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = generate(Path(cls.tmp.name) / "ops.db")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def records(self, case):
        return Records(self.db, f"{SPEC['date']}T{case['input']['reported_at']}")

    def test_every_case_can_be_looked_up_from_its_own_inputs(self):
        for case in SPEC["cases"]:
            if not case["scenario"]:
                continue
            with self.subTest(case["case_id"]):
                records, validator = self.records(case), validator_for(case)
                truth = case["image_truth"] or {}
                validator.add_ids(truth.get("meter_id") or "")
                account = case["input"]["account_id"]
                first = ({"account_id": account} if account
                         else {"meter_id": case["scenario"]["meter_id"]})
                topology = validator.call(records, "get_asset_topology", first)
                self.assertTrue(topology["ok"], topology)
                transformer = {"transformer_id": topology["transformer_id"]}
                meter = {"meter_id": topology["meter_id"]}
                for name, arguments in (("query_outage_records", transformer),
                                        ("get_meter_telemetry", meter),
                                        ("get_work_orders", transformer)):
                    result = validator.call(records, name, arguments)
                    self.assertTrue(result["ok"], result)

    def test_empty_optional_argument_is_ignored(self):
        case = CASES["C13"]
        result = validator_for(case).call(self.records(case), "get_asset_topology",
                                          {"meter_id": "MTR-45120", "account_id": ""})
        self.assertTrue(result["ok"], result)

    def test_report_ids_are_matched_in_any_case(self):
        self.assertEqual(Validator("meter mtr-45120 is dead").known_ids, {"MTR-45120"})

    def test_a_failed_lookup_adds_no_ids(self):
        case = CASES["C01"]
        validator = Validator("My meter is MTR-00000")
        result = validator.call(self.records(case), "get_meter_telemetry",
                                {"meter_id": "MTR-00000"})
        self.assertEqual(result["error"], "not_found")
        validator.add_result({"ok": False, "error": "not_found", "message": "no meter MTR-12345"})
        self.assertEqual(validator.known_ids, {"MTR-00000"})


class SchemaTest(unittest.TestCase):
    def test_schemas_match_the_lookups(self):
        for schema in schemas():
            function = schema["function"]
            target = {"retrieve_documents": DocumentIndex,
                      "propose_work_order": Proposals}.get(function["name"], Records)
            parameters = inspect.signature(getattr(target, function["name"])).parameters
            self.assertEqual(list(function["parameters"]["properties"]), list(parameters)[1:])
        self.assertEqual([s["function"]["name"] for s in schemas()], list(TOOLS))


if __name__ == "__main__":
    unittest.main()
