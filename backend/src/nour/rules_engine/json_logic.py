"""Restricted JSON-Logic for referral rules (§8.7). Whitelisted operators, size limits, three-valued results.

A missing answer, or the answer "unknown", makes a comparison *unknown* (None), never "safe" (FR-CHD-04).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

MAX_DEPTH = 20
MAX_BYTES = 32_768
UNKNOWN = "unknown"


class RuleError(ValueError):
    pass


def _cmp(op: str, a: Any, b: Any) -> bool | None:
    if a is None or b is None or (a == UNKNOWN and b != UNKNOWN):
        return None
    if op in ("==", "!="):
        return bool((a == b) == (op == "=="))
    if isinstance(a, bool) or isinstance(b, bool) or not all(isinstance(x, int | float) for x in (a, b)):
        raise RuleError(f"{op} needs numbers")
    return bool({"<": a < b, "<=": a <= b, ">": a > b, ">=": a >= b}[op])


def _at_least(need: Any, parts: list[bool | None]) -> bool | None:
    if not isinstance(need, int) or isinstance(need, bool):
        raise RuleError("at_least needs a whole number")
    yes, maybe = sum(p is True for p in parts), sum(p is None for p in parts)
    return True if yes >= need else None if yes + maybe >= need else False


def _value(node: Any, facts: Mapping[str, Any]) -> Any:
    if isinstance(node, dict) and list(node) == ["var"]:
        return facts.get(str(node["var"]))
    if isinstance(node, str | int | float | bool) or node is None:
        return node
    raise RuleError("only a fact or a plain value can be compared")


def _truth(node: Any, facts: Mapping[str, Any], depth: int) -> bool | None:
    if depth > MAX_DEPTH:
        raise RuleError("rule is nested too deeply")
    if not isinstance(node, dict) or len(node) != 1:
        raise RuleError("a rule must give yes or no")
    ((op, args),) = node.items()
    if not isinstance(args, list) or not args:
        raise RuleError(f"{op} needs a list")
    if op in ("==", "!=", "<", "<=", ">", ">="):
        if len(args) != 2:
            raise RuleError(f"{op} compares two values")
        return _cmp(op, _value(args[0], facts), _value(args[1], facts))
    if op == "and":
        parts = [_truth(a, facts, depth + 1) for a in args]
        return False if False in parts else None if None in parts else True
    if op == "or":
        return _at_least(1, [_truth(a, facts, depth + 1) for a in args])
    if op == "at_least":
        return _at_least(args[0], [_truth(a, facts, depth + 1) for a in args[1:]])
    raise RuleError(f"operator not allowed: {op}")


def evaluate(rule: Any, facts: Mapping[str, Any]) -> bool | None:
    """True = fires, False = does not, None = not enough is known."""
    try:
        size = len(json.dumps(rule))
    except (RecursionError, TypeError, ValueError) as e:
        raise RuleError("rule is not plain data") from e
    if size > MAX_BYTES:
        raise RuleError("rule is too large")
    return _truth(rule, facts, 1)
