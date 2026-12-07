"""JSON parsed from a request body ourselves (OTLP/JSON, proxy logs, OpenAPI
specs). Every way it can be unreadable is one error the caller turns into a
400: invalid JSON, and nesting so deep that parsing it, or later encoding,
storing or walking it, would hit Python's recursion limit (a 500 otherwise)."""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

# Far beyond any real payload (OTLP attribute values, OpenAPI schemas), and far
# below the depth at which json, asyncpg or our own walks give up.
MAX_JSON_DEPTH = 128


class JSONInputError(ValueError):
    """Unreadable JSON; the message is ours, safe to return."""


def check_depth(value: Any, limit: int = MAX_JSON_DEPTH) -> None:
    """Raises JSONInputError when lists and objects nest deeper than `limit`.
    Iterative, so it can't hit the recursion limit itself."""
    stack: list[tuple[Any, int]] = [(value, 1)]
    while stack:
        node, depth = stack.pop()
        children: Iterable[Any]
        if isinstance(node, dict):
            children = node.values()
        elif isinstance(node, list):
            children = node
        else:
            continue
        if depth > limit:
            raise JSONInputError(f"nested more than {limit} levels deep")
        stack.extend((child, depth + 1) for child in children)


def loads(text: str | bytes) -> Any:
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise JSONInputError(exc.msg) from exc
    except RecursionError as exc:
        raise JSONInputError(f"nested more than {MAX_JSON_DEPTH} levels deep") from exc
    check_depth(value)
    return value
