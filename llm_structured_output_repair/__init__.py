"""Deterministic LLM JSON Output Repair and JSON Schema Constraint Validator."""
from .core import (
    RepairAction,
    RepairResult,
    SchemaViolation,
    StructuredOutputError,
    repair_and_validate,
    repair_json_text,
    validate_against_schema,
)

__version__ = "0.1.0"
__all__ = [
    "RepairAction",
    "RepairResult",
    "SchemaViolation",
    "StructuredOutputError",
    "repair_and_validate",
    "repair_json_text",
    "validate_against_schema",
]
