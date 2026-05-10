"""Monkey-patch falkordb-py to inline dict-typed query parameters as
Cypher map literals before they hit the wire.

Why this exists
---------------
The cognee FalkorDB hybrid adapter (cognee-community-hybrid-adapter-falkor)
calls FalkorDB with queries like::

    MERGE (node:Label {id: $node_id})
    SET node += $properties

passing ``params = {"node_id": "abc", "properties": {...complex dict...}}``.

FalkorDB v4.18.4's parameter-prefix wire format (``CYPHER \\`name\\`=value
``) accepts scalars and lists-of-scalars but NOT maps as parameter values.
The result is a ``Failed to parse query parameter 'properties' value``
error on every node write and a zero-node graph at the end of ingestion.

The fix is to detect dict params at the falkordb-py boundary, substitute
``$<name>`` in the query string with an inlined Cypher map literal, and
drop the entry from the params dict so the remaining params are all
scalar-compatible. Cognee's property values come from internal extraction
(not user input), so inline interpolation is safe.

How it is loaded
----------------
Imported BEFORE cognee (so it patches falkordb-py before any graph object
is constructed):

* container — `docker-compose.yml` ENTRYPOINT runs
  ``import _falkor_patch`` via ``-c`` before launching cognee-mcp.
* host scripts — ``scripts/seed.py`` and ``scripts/init_db.py`` import
  this module at the top of their cognee-call code paths.
"""

from __future__ import annotations

import json
import math
import re
from numbers import Number
from typing import Any, Mapping


# ----- value formatting --------------------------------------------------- #

# Identifier characters that don't need backtick-quoting when used as a
# Cypher map key. Anything else gets wrapped in backticks.
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_VECF32_RE = re.compile(r"vecf32\(\[([^\]]*)\]\)")


def _format_str(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("'", "\\'")
    return f"'{escaped}'"


def _as_plain_sequence(value: Any) -> Any:
    """Convert numpy/pydantic vector-ish values to plain Python containers."""
    if isinstance(value, (str, bytes, bytearray, Mapping)):
        return value
    tolist = getattr(value, "tolist", None)
    if callable(tolist):
        return tolist()
    return value


def _is_number(value: Any) -> bool:
    return isinstance(value, Number) and not isinstance(value, bool)


def _is_vector_like(value: Any) -> bool:
    value = _as_plain_sequence(value)
    return (
        isinstance(value, (list, tuple))
        and bool(value)
        and all(_is_number(item) for item in value)
    )


def _format_number(value: Any) -> str:
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    number = float(value)
    if math.isfinite(number):
        return repr(number)
    return "0.0"


def _format_vector(value: Any) -> str:
    values = _as_plain_sequence(value)
    return "[" + ", ".join(_format_number(v) for v in values) + "]"


def _format_vecf32(value: Any) -> str | None:
    value = _as_plain_sequence(value)
    if isinstance(value, str) and value.startswith("vecf32("):
        return _normalize_vecf32_literals(value)
    if _is_vector_like(value):
        return f"vecf32({_format_vector(value)})"
    return None


def _format_property_access(alias: str, key: str) -> str:
    prop = key if _IDENT_RE.match(key) else f"`{key}`"
    return f"{alias}.{prop}"


def _normalize_vecf32_literals(query: str) -> str:
    """Rewrite numpy-style space-separated vector literals for FalkorDB."""

    def repl(match: re.Match[str]) -> str:
        body = match.group(1).strip()
        if not body:
            return "vecf32([])"
        parts = [part.strip() for part in body.split(",")] if "," in body else body.split()
        return "vecf32([" + ", ".join(part for part in parts if part) + "])"

    return _VECF32_RE.sub(repl, query)


def _format_value(value: Any) -> str:
    """Return a Cypher literal for *value* suitable for inlining."""
    value = _as_plain_sequence(value)
    if value is None:
        return "null"
    if isinstance(value, bool):                # must come before int
        return "true" if value else "false"
    if _is_number(value):
        return _format_number(value)
    if isinstance(value, str):
        if value.startswith("vecf32("):
            return _normalize_vecf32_literals(value)
        return _format_str(value)
    if _is_vector_like(value):
        return _format_vector(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_format_value(v) for v in value) + "]"
    if isinstance(value, Mapping):
        return _format_map(value)
    # Fallback — stringify whatever it is (datetime, UUID, …).
    return _format_str(str(value))


def _format_map(d: Mapping[str, Any]) -> str:
    if not d:
        return "{}"
    pairs = []
    for k, v in d.items():
        key = str(k)
        cypher_key = key if _IDENT_RE.match(key) else f"`{key}`"
        if key.endswith("_vector") and _is_vector_like(v):
            value = f"vecf32({_format_vector(v)})"
        else:
            value = _format_value(v)
        pairs.append(f"{cypher_key}: {value}")
    return "{" + ", ".join(pairs) + "}"


# ----- the patch ----------------------------------------------------------- #


def _inline_dict_params(query: str, params: Mapping[str, Any] | None):
    """Return (rewritten_query, scalar_only_params).

    Any param whose value is a dict gets substituted into the query as a
    map literal at every ``$name`` occurrence and removed from the params
    dict. Scalar / list / None params pass through unchanged.
    """
    if not params:
        return _normalize_vecf32_literals(query), params

    new_query = _normalize_vecf32_literals(query)
    new_params: dict[str, Any] = {}
    vector_assignments: list[str] = []
    for name, value in params.items():
        if isinstance(value, Mapping):
            map_value = value

            set_match = re.search(
                rf"SET\s+([A-Za-z_][A-Za-z0-9_]*)\s*\+=\s*\${re.escape(name)}\b",
                new_query,
                flags=re.IGNORECASE,
            )
            if set_match:
                alias = set_match.group(1)
                scalar_map: dict[str, Any] = {}
                for key, item in value.items():
                    key_str = str(key)
                    if key_str.endswith("_vector"):
                        vec = _format_vecf32(item)
                        if vec is not None:
                            vector_assignments.append(
                                f"{_format_property_access(alias, key_str)} = {vec}"
                            )
                        continue
                    scalar_map[key_str] = item
                map_value = scalar_map

            literal = _format_map(map_value)
            pattern = re.compile(rf"\$\b{re.escape(name)}\b")
            new_query = pattern.sub(literal, new_query)
        else:
            new_params[name] = value
    if vector_assignments:
        new_query += ", " + ", ".join(vector_assignments)
    return new_query, new_params


def _wrap(method):
    """Wrap a Graph.query-style method so dict params are inlined first."""

    if getattr(method, "_falkor_inline_patched", False):
        return method  # idempotent

    def wrapper(self, q, params=None, *args, **kwargs):
        q2, p2 = _inline_dict_params(q, params)
        return method(self, q2, p2, *args, **kwargs)

    wrapper._falkor_inline_patched = True  # type: ignore[attr-defined]
    wrapper.__wrapped__ = method            # type: ignore[attr-defined]
    return wrapper


def install() -> None:
    """Idempotently install the patch on every Graph class we can find."""
    try:
        import falkordb
    except ImportError:                       # pragma: no cover
        return

    # falkordb-py exposes both sync (Graph) and async (AsyncGraph) classes.
    # We patch every Graph-like class that has a `query` method, so map
    # params get inlined regardless of which adapter path Cognee uses.
    seen = set()
    for module_name in (
        "falkordb.graph",
        "falkordb.asyncio.graph",
        "falkordb",
    ):
        mod = None
        try:
            mod = __import__(module_name, fromlist=["*"])
        except ImportError:
            continue
        for attr in dir(mod):
            cls = getattr(mod, attr, None)
            if not isinstance(cls, type):
                continue
            if cls in seen:
                continue
            seen.add(cls)
            qmethod = getattr(cls, "query", None)
            if callable(qmethod) and not getattr(qmethod, "_falkor_inline_patched", False):
                cls.query = _wrap(qmethod)            # type: ignore[assignment]
            # FalkorDB-py also exposes ``ro_query`` for read-only queries.
            roq = getattr(cls, "ro_query", None)
            if callable(roq) and not getattr(roq, "_falkor_inline_patched", False):
                cls.ro_query = _wrap(roq)             # type: ignore[assignment]


# Run on import so simply ``import _falkor_patch`` is enough.
install()
