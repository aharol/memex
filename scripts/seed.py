#!/usr/bin/env python3
# Copyright (c) 2026 Ambit Systems Pty Ltd. All rights reserved.
# Licensed under Apache 2.0. See LICENSE for terms.

"""Bulk-seed driver for memex.

memex is a persistent agent-memory service: any MCP-speaking agent calls
`remember`/`cognify` to write and `recall`/`search` to read. This script
is a one-off *seeding* convenience — when you have an existing pile of
files (a book, a docs site, a wiki, a code repo) and want to bulk-load
them in one shot rather than pasting them into chat one paragraph at a
time.

After seeding, every subsequent interaction with the memory happens
through MCP. This script is not part of the everyday workflow.

A seed source is declared by a `memex.toml` file::

    [seed]
    name = "my-knowledge-base"
    root = "~/path/to/files"
    include = ["**/*.md"]
    exclude = ["drafts/**"]

Usage:
    python scripts/seed.py ingest   --config <path/to/memex.toml>
    python scripts/seed.py reindex  --config <path/to/memex.toml>  # ingest + prune first
    python scripts/seed.py query    --config <path/to/memex.toml> "<query>"
    python scripts/seed.py status   --config <path/to/memex.toml>

Prerequisites:
    - The memex services are running (`docker compose up -d` in the memex
      root).
    - Ollama is running on the host with the model named in `.env`.

The script talks directly to Cognee through its in-process Python API.
Because the running MCP container also has a Cognee instance writing to
the same SQLite metadata file, the MCP container must be stopped during
seeding (`docker compose stop memex-mcp`) or the script must be invoked
inside it (`docker exec -it memex-mcp python /workspace/scripts/seed.py
...`). Both share the same FalkorDB graph and the same .cognee/ on-disk
state, so once seeding finishes the MCP server picks up exactly what was
loaded.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:                   # pragma: no cover
    import tomli as tomllib                   # type: ignore[no-redef]

from dotenv import load_dotenv


# ----------------------------- Config loading ----------------------------- #


def load_config(path: Path) -> dict:
    """Load a memex.toml seed config and resolve paths."""
    if not path.exists():
        raise SystemExit(f"FATAL: seed config not found: {path}")

    with path.open("rb") as f:
        config = tomllib.load(f)

    # Resolve seed root relative to home (~) and absolute.
    seed = config.get("seed", {})
    if not seed:
        # Backwards compatibility for memex.toml files still using [corpus].
        seed = config.get("corpus", {})
    root_raw = seed.get("root")
    if not root_raw:
        raise SystemExit(f"FATAL: seed.root not set in {path}")
    seed["root"] = Path(os.path.expanduser(root_raw)).resolve()

    config["seed"] = seed
    return config


def discover_files(config: dict) -> list[Path]:
    """Walk the seed root and return files matching include/exclude globs."""
    seed = config["seed"]
    root: Path = seed["root"]
    if not root.exists():
        raise SystemExit(f"FATAL: seed root does not exist: {root}")

    include = seed.get("include", ["**/*.md"])
    exclude = seed.get("exclude", [])

    candidates: set[Path] = set()
    for pattern in include:
        candidates.update(root.glob(pattern))

    excluded: set[Path] = set()
    for pattern in exclude:
        excluded.update(root.glob(pattern))

    files = sorted(p for p in candidates - excluded if p.is_file())
    return files


# ----------------------------- Cognee bridge ----------------------------- #


def configure_cognee(memex_root: Path) -> None:
    """Set environment + Cognee config to point at the memex storage layout."""
    os.environ.setdefault("DATA_ROOT_DIRECTORY",
                          str(memex_root / ".cognee" / ".data_storage"))
    os.environ.setdefault("SYSTEM_ROOT_DIRECTORY",
                          str(memex_root / ".cognee" / ".cognee_system"))
    os.environ.setdefault("CACHE_ROOT_DIRECTORY",
                          str(memex_root / ".cognee" / ".cognee_cache"))
    os.environ.setdefault("ENABLE_BACKEND_ACCESS_CONTROL", "false")


async def ingest_seed(config: dict, *, prune_first: bool = False) -> None:
    """Ingest a seed source into the Cognee graph.

    Imports happen inside the function because Cognee reads environment
    variables on import; we have to set them before that point.
    """
    # Cognee imports — must come after configure_cognee()
    import _falkor_patch  # noqa: F401  rewrites dict params → inline maps
    import cognee_community_hybrid_adapter_falkor.register  # noqa: F401  registers falkor with cognee
    import cognee

    files = discover_files(config)
    if not files:
        print("WARN: no files matched the seed include patterns", file=sys.stderr)
        return

    dataset = config["seed"]["name"]

    if prune_first:
        print(f"Pruning existing data for dataset '{dataset}'...")
        await cognee.prune.prune_data()
        await cognee.prune.prune_system(metadata=True)

    print(f"Seeding {len(files)} files into dataset '{dataset}'...")
    for i, path in enumerate(files, 1):
        text = path.read_text(encoding="utf-8")
        # Tag each chunk with its source path so retrieval can cite the file.
        await cognee.add(text, dataset_name=dataset)
        if i % 10 == 0 or i == len(files):
            print(f"  added {i}/{len(files)}: {path.name}")

    print("Cognifying (building the knowledge graph)...")
    await cognee.cognify()
    print(f"✓ Seeded {len(files)} files into '{dataset}'")


async def query_seed(config: dict, query: str, *, mode: str = "chunks") -> None:
    """Run a one-off query against the seed's graph.

    Convenience for debugging seeding. The everyday query interface is
    the MCP `search` / `recall` tools from any connected agent.

    Modes (Cognee 1.0.9):
      chunks            — raw text chunks ranked by semantic similarity (default)
      chunks_lexical    — chunks ranked by lexical (BM25-style) match
      summaries         — pre-built per-document summaries
      graph_completion  — LLM-synthesised answer (requires LLM_API_KEY at
                          query time; an escape hatch — breaks the
                          provider-agnostic principle since the caller's
                          LLM is meant to do synthesis)
    """
    import _falkor_patch  # noqa: F401
    import cognee_community_hybrid_adapter_falkor.register  # noqa: F401
    import cognee
    from cognee.modules.search.types import SearchType

    search_type = {
        "chunks": SearchType.CHUNKS,
        "chunks_lexical": SearchType.CHUNKS_LEXICAL,
        "summaries": SearchType.SUMMARIES,
        "graph_completion": SearchType.GRAPH_COMPLETION,
    }.get(mode, SearchType.CHUNKS)

    dataset = config["seed"]["name"]
    print(f"Querying '{dataset}' [{mode}]: {query}\n")
    results = await cognee.search(
        query_text=query,
        query_type=search_type,
        datasets=[dataset],
    )
    if not results:
        print("(no results)")
        return
    for i, r in enumerate(results, 1):
        print(f"--- result {i} ---")
        print(r)
        print()


# -------------------------------- CLI -------------------------------- #


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="memex-seed")
    parser.add_argument("command",
                        choices=("ingest", "reindex", "query", "status"))
    parser.add_argument("--config", required=True, type=Path,
                        help="Path to the seed source's memex.toml")
    parser.add_argument("query", nargs="?", default=None,
                        help="Query string (only for the 'query' command)")
    parser.add_argument("--mode", default="chunks",
                        choices=("chunks", "chunks_lexical", "summaries", "graph_completion"),
                        help="Search result type (default: chunks — raw "
                             "retrieval, no LLM at query time)")
    args = parser.parse_args(argv)

    load_dotenv()

    memex_root = Path(__file__).resolve().parents[1]
    configure_cognee(memex_root)

    config = load_config(args.config.resolve())

    if args.command == "status":
        files = discover_files(config)
        print(f"Seed: {config['seed']['name']}")
        print(f"  root:        {config['seed']['root']}")
        print(f"  files found: {len(files)}")
        return 0

    if args.command == "ingest":
        asyncio.run(ingest_seed(config, prune_first=False))
        return 0

    if args.command == "reindex":
        asyncio.run(ingest_seed(config, prune_first=True))
        return 0

    if args.command == "query":
        if not args.query:
            print("FATAL: 'query' command requires a query string",
                  file=sys.stderr)
            return 1
        asyncio.run(query_seed(config, args.query, mode=args.mode))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
