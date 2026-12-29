# LLM Structured Output Repair ⚡

<p align="center">
  <img src="assets/architecture.svg" alt="LLM Structured Output Repair Architecture" width="100%">
</p>

<p align="center">
  <a href="https://github.com/ejajmahmud/llm-structured-output-repair/releases"><img src="https://img.shields.io/github/v/release/ejajmahmud/llm-structured-output-repair?color=blue&label=version" alt="GitHub release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT"></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/python-3.9+-3776AB.svg?style=flat&logo=python&logoColor=white" alt="Python 3.9+"></a>
  <a href="https://github.com/ejajmahmud/llm-structured-output-repair/actions"><img src="https://img.shields.io/badge/tests-passing-brightgreen.svg" alt="Tests"></a>
</p>

**LLM Structured Output Repair** is a production-ready developer tool and connector: Repairs truncated, fenced, trailing-comma, or single-quoted LLM JSON outputs and validates against JSON Schema.

---

## 🚀 Problem Statement

LLMs frequently wrap JSON in markdown fences, emit Python-style single quotes, True/False/None literals, trailing commas, or hit max_tokens mid-object, causing brittle json.loads failures and expensive re-prompt retries.

---

## ⚡ Architecture Flow

```mermaid
flowchart LR
    Raw["Raw LLM Output"] --> Fence["Markdown Fence & Prose Stripper"]
    Fence --> Lex["Quote, Literal & Comma Repair"]
    Lex --> Trunc["Truncation Stack Balancer"]
    Trunc --> Parse["json.loads"]
    Parse --> Schema["JSON Schema Constraint Validator"]
    Schema --> Out["RepairResult"]
```

---

## 📊 Performance Benchmarks

| Metric | Naive json.loads | Re-prompt on Error | LLM Structured Output Repair | Improvement |
|---|---|---|---|---|
| Fenced / Single-Quoted JSON | Fails | +1 LLM round-trip | Repaired deterministically | **0 extra LLM calls** |
| Truncated Stream Recovery | Fails | Full retry cost | Closes dangling string/containers | **Recovers partial payloads** |
| Schema Conformance | Unchecked | Separate step | Validates types, required, enums | **Single-pass guarantee** |

---

## 🛠️ Installation & Quickstart

```bash
pip install llm_structured_output_repair
```

### Python API

```python
from llm_structured_output_repair import repair_and_validate

raw = '''Here is the result:
```json
{'tool': 'search', 'limit': 5, 'active': True, 'tags': ['ai', 'llm',],
```'''
schema = {
    "type": "object",
    "required": ["tool", "limit", "active"],
    "properties": {
        "tool": {"type": "string"},
        "limit": {"type": "integer", "minimum": 1},
        "active": {"type": "boolean"},
        "tags": {"type": "array", "items": {"type": "string"}},
    },
}
res = repair_and_validate(raw, schema=schema)
print(res.valid, res.data, res.actions)
```

### CLI Usage

```bash
llm-structured-output-repair --help
```

---

## 📄 License

MIT License © 2026 Ejaj Mahmud
