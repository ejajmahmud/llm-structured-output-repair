"""CLI entrypoint for llm-structured-output-repair."""
import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from .core import StructuredOutputError, repair_and_validate


def _demo_cases() -> List[Dict[str, Any]]:
    schema = {
        "type": "object",
        "required": ["action", "confidence", "tags"],
        "properties": {
            "action": {"type": "string"},
            "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
            "tags": {"type": "array", "items": {"type": "string"}},
            "retry": {"type": "boolean"},
        },
    }
    raw = (
        "Sure! Here is the structured payload:\n"
        "```json\n"
        "{'action': 'escalate', 'confidence': 0.92, 'retry': False, 'tags': ['billing', 'urgent',],\n"
        "```"
    )
    return [{"raw": raw, "schema": schema}]


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="llm-structured-output-repair",
        description="Repair malformed or truncated LLM JSON outputs and validate against JSON Schema.",
    )
    parser.add_argument("--demo", action="store_true", help="Run built-in malformed JSON repair demo")
    parser.add_argument("--input", type=str, help="Path to raw text or JSON file with {raw, schema}")
    parser.add_argument("--schema", type=str, help="Optional path to JSON Schema file")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)

    if args.demo:
        results = [repair_and_validate(c["raw"], c["schema"]).to_dict() for c in _demo_cases()]
        if args.json:
            print(json.dumps({"demo": True, "results": results}, indent=2))
        else:
            r = results[0]
            print(f"valid={r['valid']} actions={len(r['actions'])} data={json.dumps(r['data'])}")
        return 0

    if not args.input:
        parser.error("Provide --input <path> or --demo")

    try:
        raw_content = Path(args.input).read_text(encoding="utf-8")
        schema = None
        if args.schema:
            schema = json.loads(Path(args.schema).read_text(encoding="utf-8"))
        try:
            maybe_bundle = json.loads(raw_content)
            if isinstance(maybe_bundle, dict) and "raw" in maybe_bundle and isinstance(maybe_bundle["raw"], str):
                raw_text = maybe_bundle["raw"]
                if schema is None:
                    schema = maybe_bundle.get("schema")
            else:
                raw_text = raw_content
        except json.JSONDecodeError:
            raw_text = raw_content
        result = repair_and_validate(raw_text, schema=schema)
    except (OSError, json.JSONDecodeError, StructuredOutputError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(result.to_dict(), indent=2))
    else:
        print(f"valid={result.valid} actions={len(result.actions)} errors={len(result.schema_errors)}")
        print(result.repaired_text)
    return 0 if result.valid else 1


if __name__ == "__main__":
    raise SystemExit(main())
