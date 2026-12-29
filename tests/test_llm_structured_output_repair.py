import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from llm_structured_output_repair import (
    StructuredOutputError,
    repair_and_validate,
    repair_json_text,
)
from llm_structured_output_repair.cli import main


class TestLlmStructuredOutputRepair(unittest.TestCase):
    def test_repairs_fenced_single_quoted_python_literals_and_trailing_commas(self):
        raw = (
            "Assistant response:\n"
            "```json\n"
            "{'name': \"O'Connor\", 'enabled': True, 'fallback': None, 'items': [1, 2,], // comment\n"
            "}\n"
            "```"
        )
        repaired_text, data, actions = repair_json_text(raw)
        self.assertEqual(data["name"], "O'Connor")
        self.assertTrue(data["enabled"])
        self.assertIsNone(data["fallback"])
        self.assertEqual(data["items"], [1, 2])
        self.assertTrue(len(actions) >= 4)
        self.assertEqual(json.loads(repaired_text), data)

    def test_repairs_truncated_nested_object_and_unterminated_string(self):
        raw = '{"steps": [{"tool": "fetch", "args": {"url": "https://example.com'
        res = repair_and_validate(raw)
        self.assertTrue(res.valid)
        self.assertEqual(res.data["steps"][0]["args"]["url"], "https://example.com")

    def test_drops_dangling_key_and_fills_colon_truncation(self):
        _, data_key, _ = repair_json_text('{"ok": true, "dangling_key"')
        self.assertEqual(data_key, {"ok": True})
        _, data_colon, _ = repair_json_text('{"ok": true, "pending":')
        self.assertEqual(data_colon, {"ok": True, "pending": None})

    def test_schema_validation_catches_missing_required_and_type_mismatch(self):
        schema = {
            "type": "object",
            "required": ["id", "score"],
            "additionalProperties": False,
            "properties": {
                "id": {"type": "string", "minLength": 3},
                "score": {"type": "integer", "minimum": 0, "maximum": 100},
            },
        }
        res = repair_and_validate('{"id": "ab", "extra": 1}', schema=schema)
        self.assertFalse(res.valid)
        paths = {e.path for e in res.schema_errors}
        self.assertIn("$.score", paths)
        self.assertIn("$.id", paths)
        self.assertIn("$.extra", paths)

    def test_empty_or_unrecoverable_input_raises_error(self):
        with self.assertRaises(StructuredOutputError):
            repair_and_validate("   ")
        with self.assertRaises(StructuredOutputError):
            repair_and_validate("No JSON here at all")

    def test_cli_demo_and_input_file(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = main(["--demo", "--json"])
        self.assertEqual(rc, 0)
        demo_out = json.loads(buf.getvalue())
        self.assertTrue(demo_out["results"][0]["valid"])

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "malformed.txt"
            s = Path(tmp) / "schema.json"
            p.write_text("```json\n{'count': 3,}\n```", encoding="utf-8")
            s.write_text(json.dumps({"type": "object", "required": ["count"], "properties": {"count": {"type": "integer"}}}), encoding="utf-8")
            out = io.StringIO()
            with redirect_stdout(out):
                rc2 = main(["--input", str(p), "--schema", str(s), "--json"])
            self.assertEqual(rc2, 0)
            self.assertEqual(json.loads(out.getvalue())["data"], {"count": 3})


if __name__ == "__main__":
    unittest.main()
