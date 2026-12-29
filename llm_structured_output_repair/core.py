"""Core state-machine repair and JSON Schema validator for malformed LLM outputs."""
import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


FENCE_OPEN_RE = re.compile(r"```(?:json|JSON|javascript|js|python)?\s*\r?\n?")
IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class StructuredOutputError(ValueError):
    """Raised when LLM output cannot be repaired into valid JSON or schema is invalid."""


@dataclass(frozen=True)
class RepairAction:
    """Single deterministic repair transformation applied to input text."""

    kind: str
    detail: str

    def to_dict(self) -> Dict[str, str]:
        return {"kind": self.kind, "detail": self.detail}


@dataclass(frozen=True)
class SchemaViolation:
    """JSON Schema constraint violation."""

    path: str
    expected: str
    actual: str
    message: str

    def to_dict(self) -> Dict[str, str]:
        return {
            "path": self.path,
            "expected": self.expected,
            "actual": self.actual,
            "message": self.message,
        }


@dataclass
class RepairResult:
    """Complete result from JSON repair and optional schema validation."""

    repaired_text: str
    data: Any
    actions: List[RepairAction] = field(default_factory=list)
    schema_errors: List[SchemaViolation] = field(default_factory=list)
    valid: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {
            "repaired_text": self.repaired_text,
            "data": self.data,
            "actions": [a.to_dict() for a in self.actions],
            "schema_errors": [e.to_dict() for e in self.schema_errors],
            "valid": self.valid,
        }


def _strip_fences_and_prose(text: str, actions: List[RepairAction]) -> str:
    stripped = text.strip()
    fence_match = FENCE_OPEN_RE.search(stripped)
    if fence_match:
        start = fence_match.end()
        end_idx = stripped.find("```", start)
        if end_idx != -1:
            stripped = stripped[start:end_idx].strip()
            actions.append(RepairAction("STRIP_FENCE", "Extracted content inside markdown code fence"))
        else:
            stripped = stripped[start:].strip()
            actions.append(RepairAction("STRIP_UNCLOSED_FENCE", "Extracted content after unclosed markdown fence"))

    first_brace = stripped.find("{")
    first_bracket = stripped.find("[")
    candidates = [idx for idx in (first_brace, first_bracket) if idx != -1]
    if candidates:
        start_idx = min(candidates)
        if start_idx > 0:
            stripped = stripped[start_idx:]
            actions.append(RepairAction("TRIM_PREAMBLE", f"Trimmed {start_idx} leading prose characters"))
    return stripped


def _normalize_lexical(text: str, actions: List[RepairAction]) -> str:
    """Normalize comments, single-quoted strings, Python literals, and unquoted keys."""
    out: List[str] = []
    i = 0
    n = len(text)
    converted_single = False
    stripped_comments = False
    converted_literals = False
    quoted_keys = False

    while i < n:
        ch = text[i]
        # Double-quoted string literal: copy verbatim with escapes
        if ch == '"':
            out.append(ch)
            i += 1
            while i < n:
                c = text[i]
                out.append(c)
                if c == "\\" and i + 1 < n:
                    out.append(text[i + 1])
                    i += 2
                    continue
                i += 1
                if c == '"':
                    break
            continue

        # Single-quoted string literal -> convert to double-quoted JSON string
        if ch == "'":
            converted_single = True
            out.append('"')
            i += 1
            while i < n:
                c = text[i]
                if c == "\\" and i + 1 < n:
                    nxt = text[i + 1]
                    if nxt == "'":
                        out.append("'")
                    else:
                        out.append("\\")
                        out.append(nxt)
                    i += 2
                    continue
                if c == '"':
                    out.append('\\"')
                    i += 1
                    continue
                if c == "'":
                    out.append('"')
                    i += 1
                    break
                out.append(c)
                i += 1
            else:
                out.append('"')
            continue

        # Line comment //
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            stripped_comments = True
            i += 2
            while i < n and text[i] not in "\r\n":
                i += 1
            continue

        # Block comment /* ... */
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            stripped_comments = True
            end = text.find("*/", i + 2)
            i = (end + 2) if end != -1 else n
            continue

        # Identifier tokens: Python literals (True/False/None) or unquoted object keys
        if ch.isalpha() or ch == "_":
            j = i + 1
            while j < n and (text[j].isalnum() or text[j] == "_"):
                j += 1
            token = text[i:j]
            k = j
            while k < n and text[k] in " \t\r\n":
                k += 1
            if k < n and text[k] == ":":
                quoted_keys = True
                out.append(f'"{token}"')
                i = j
                continue
            if token == "True":
                converted_literals = True
                out.append("true")
                i = j
                continue
            if token == "False":
                converted_literals = True
                out.append("false")
                i = j
                continue
            if token == "None":
                converted_literals = True
                out.append("null")
                i = j
                continue
            out.append(token)
            i = j
            continue

        out.append(ch)
        i += 1

    if converted_single:
        actions.append(RepairAction("SINGLE_TO_DOUBLE_QUOTES", "Converted single-quoted strings to double quotes"))
    if stripped_comments:
        actions.append(RepairAction("STRIP_COMMENTS", "Removed JS-style comments"))
    if converted_literals:
        actions.append(RepairAction("PYTHON_LITERALS", "Converted True/False/None to true/false/null"))
    if quoted_keys:
        actions.append(RepairAction("QUOTE_UNQUOTED_KEYS", "Wrapped unquoted object keys in double quotes"))
    return "".join(out)


def _strip_trailing_commas(text: str, actions: List[RepairAction]) -> str:
    out: List[str] = []
    i = 0
    n = len(text)
    in_string = False
    removed = 0

    while i < n:
        ch = text[i]
        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            while i < n:
                c = text[i]
                out.append(c)
                if c == "\\" and i + 1 < n:
                    out.append(text[i + 1])
                    i += 2
                    continue
                i += 1
                if c == '"':
                    in_string = False
                    break
            continue

        if not in_string and ch == ",":
            k = i + 1
            while k < n and text[k] in " \t\r\n":
                k += 1
            if k < n and text[k] in "}]":
                removed += 1
                i += 1
                continue
        out.append(ch)
        i += 1

    if removed:
        actions.append(RepairAction("STRIP_TRAILING_COMMAS", f"Removed {removed} trailing comma(s)"))
    return "".join(out)


def _close_truncated_json(text: str, actions: List[RepairAction]) -> str:
    """Close unterminated strings and balance truncated { / [ container stacks."""
    s = text.rstrip()
    if not s:
        raise StructuredOutputError("Input contains no JSON content after stripping")

    # Trim trailing dangling backslash or comma before balancing
    if s.endswith("\\"):
        s = s[:-1]
        actions.append(RepairAction("DROP_DANGLING_ESCAPE", "Removed trailing incomplete escape backslash"))

    stack: List[str] = []
    in_string = False
    i = 0
    n = len(s)
    last_complete_end = 0
    while i < n:
        ch = s[i]
        if in_string:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                in_string = False
            i += 1
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            stack.append("}")
        elif ch == "[":
            stack.append("]")
        elif ch in ("}", "]"):
            if stack and stack[-1] == ch:
                stack.pop()
                if not stack:
                    last_complete_end = i + 1
        i += 1

    if not stack and not in_string and last_complete_end > 0 and last_complete_end < len(s):
        trailing = s[last_complete_end:].strip()
        if trailing:
            s = s[:last_complete_end]
            actions.append(RepairAction("TRIM_POSTAMBLE", "Removed trailing non-JSON postamble text"))
            return s

    if in_string:
        s = s + '"'
        actions.append(RepairAction("CLOSE_STRING", "Closed unterminated string literal"))

    # Handle truncated trailing key/colon/comma in object or array
    trimmed = s.rstrip()
    if trimmed.endswith(","):
        s = trimmed[:-1]
        actions.append(RepairAction("DROP_TRUNCATED_COMMA", "Removed trailing comma from truncated container"))
    elif trimmed.endswith(":"):
        s = trimmed + " null"
        actions.append(RepairAction("FILL_TRUNCATED_VALUE", "Inserted null for truncated key-value pair"))
    elif stack and stack[-1] == "}":
        # Check if object ends with a bare key string without colon: {"a": 1, "b"
        m = re.search(r'(?:,|\{)\s*"[^"]*"\s*$', trimmed)
        if m:
            comma_or_brace = trimmed[m.start()]
            if comma_or_brace == ",":
                s = trimmed[: m.start()]
            else:
                s = trimmed[: m.start() + 1]
            actions.append(RepairAction("DROP_DANGLING_KEY", "Removed truncated object key without value"))

    if stack:
        closers = "".join(reversed(stack))
        s = s + closers
        actions.append(RepairAction("BALANCE_CONTAINERS", f"Appended {closers!r} to close truncated JSON"))

    return s


def repair_json_text(raw_text: str) -> Tuple[str, Any, List[RepairAction]]:
    """Repair malformed or truncated LLM JSON text and parse it into Python data."""
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise StructuredOutputError("raw_text must be a non-empty string")
    actions: List[RepairAction] = []
    stage1 = _strip_fences_and_prose(raw_text, actions)
    stage2 = _normalize_lexical(stage1, actions)
    stage3 = _strip_trailing_commas(stage2, actions)
    stage4 = _close_truncated_json(stage3, actions)
    # One final trailing-comma pass in case closing dropped a dangling key
    stage5 = _strip_trailing_commas(stage4, actions)
    try:
        parsed = json.loads(stage5)
    except json.JSONDecodeError as exc:
        raise StructuredOutputError(f"Unable to parse repaired JSON: {exc}") from exc
    return stage5, parsed, actions


def _matches_type(value: Any, expected_type: str) -> bool:
    if expected_type == "object":
        return isinstance(value, dict)
    if expected_type == "array":
        return isinstance(value, list)
    if expected_type == "string":
        return isinstance(value, str)
    if expected_type == "boolean":
        return isinstance(value, bool)
    if expected_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected_type == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected_type == "null":
        return value is None
    return True


def validate_against_schema(data: Any, schema: Dict[str, Any], path: str = "$") -> List[SchemaViolation]:
    """Validate parsed JSON data against common JSON Schema Draft-2020-12 constraints."""
    if not isinstance(schema, dict):
        raise StructuredOutputError("schema must be a JSON object")
    errors: List[SchemaViolation] = []

    expected_type = schema.get("type")
    if expected_type is not None:
        allowed_types = expected_type if isinstance(expected_type, list) else [expected_type]
        if not any(_matches_type(data, t) for t in allowed_types):
            errors.append(
                SchemaViolation(
                    path=path,
                    expected=str(expected_type),
                    actual=type(data).__name__,
                    message=f"Expected type {expected_type}, got {type(data).__name__}",
                )
            )
            return errors

    if "enum" in schema and data not in schema["enum"]:
        errors.append(
            SchemaViolation(
                path=path,
                expected=f"one of {schema['enum']}",
                actual=repr(data),
                message=f"Value {data!r} is not in enum",
            )
        )

    if isinstance(data, str):
        if "minLength" in schema and len(data) < schema["minLength"]:
            errors.append(
                SchemaViolation(path, f"len >= {schema['minLength']}", str(len(data)), "String shorter than minLength")
            )
        if "maxLength" in schema and len(data) > schema["maxLength"]:
            errors.append(
                SchemaViolation(path, f"len <= {schema['maxLength']}", str(len(data)), "String exceeds maxLength")
            )

    if isinstance(data, (int, float)) and not isinstance(data, bool):
        if "minimum" in schema and data < schema["minimum"]:
            errors.append(
                SchemaViolation(path, f">= {schema['minimum']}", str(data), "Number below minimum")
            )
        if "maximum" in schema and data > schema["maximum"]:
            errors.append(
                SchemaViolation(path, f"<= {schema['maximum']}", str(data), "Number exceeds maximum")
            )

    if isinstance(data, dict):
        for req_key in schema.get("required", []):
            if req_key not in data:
                errors.append(
                    SchemaViolation(
                        path=f"{path}.{req_key}",
                        expected="present required key",
                        actual="missing",
                        message=f"Missing required property {req_key!r}",
                    )
                )
        props = schema.get("properties", {})
        if isinstance(props, dict):
            for key, subschema in props.items():
                if key in data and isinstance(subschema, dict):
                    errors.extend(validate_against_schema(data[key], subschema, path=f"{path}.{key}"))
            if schema.get("additionalProperties") is False:
                for key in data:
                    if key not in props:
                        errors.append(
                            SchemaViolation(
                                path=f"{path}.{key}",
                                expected="defined property",
                                actual="additional property",
                                message=f"Unexpected additional property {key!r}",
                            )
                        )

    if isinstance(data, list):
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for idx, item in enumerate(data):
                errors.extend(validate_against_schema(item, item_schema, path=f"{path}[{idx}]"))

    return errors


def repair_and_validate(raw_text: str, schema: Optional[Dict[str, Any]] = None) -> RepairResult:
    """Repair raw LLM text and optionally validate against a JSON Schema."""
    repaired_text, data, actions = repair_json_text(raw_text)
    schema_errors: List[SchemaViolation] = []
    if schema is not None:
        schema_errors = validate_against_schema(data, schema)
    return RepairResult(
        repaired_text=repaired_text,
        data=data,
        actions=actions,
        schema_errors=schema_errors,
        valid=(len(schema_errors) == 0),
    )
