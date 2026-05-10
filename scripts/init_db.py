#!/usr/bin/env python3
"""Reset the Cognee database (NetworkX graph + LanceDB vector store).

memex uses Cognee's embedded defaults — both graph and vector storage
live as files under .cognee/ on the host. There is no external DB server
to coordinate with, so this script just calls Cognee's own prune API to
flush both stores.
"""

import asyncio
import os
import sys

from dotenv import load_dotenv


def _has_existing_db(db_dir: str) -> bool:
    """Return True if the Cognee database directory contains any files."""
    if not os.path.isdir(db_dir):
        return False
    return any(entry.is_file() for entry in os.scandir(db_dir))


def confirm_reinitialize(db_dir: str) -> None:
    """Ask the user before reinitializing an existing database."""
    if not _has_existing_db(db_dir):
        return

    prompt = (
        f"Database files already exist in {db_dir}.\n"
        "Re-initializing will clear existing Cognee data.\n"
        "Continue? [y/N]: "
    )
    answer = input(prompt).strip().lower()
    if answer not in {"y", "yes"}:
        print("Aborting init-db; existing database left untouched.")
        sys.exit(0)


async def initialize_cognee() -> None:
    """Reset the Cognee data + system stores."""
    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    # Set storage paths BEFORE importing cognee (cognee reads these on import).
    # These MUST be absolute paths.
    os.environ["DATA_ROOT_DIRECTORY"] = os.path.join(project_root, ".cognee", ".data_storage")
    os.environ["SYSTEM_ROOT_DIRECTORY"] = os.path.join(project_root, ".cognee", ".cognee_system")
    os.environ["CACHE_ROOT_DIRECTORY"] = os.path.join(project_root, ".cognee", ".cognee_cache")

    # Disable multi-user access control for now (single-user local setup)
    os.environ["ENABLE_BACKEND_ACCESS_CONTROL"] = "false"

    # CRITICAL: imports must happen AFTER the env vars above are set;
    # cognee reads them at import time. The falkor patch + adapter
    # registration must come BEFORE cognee.
    import _falkor_patch  # noqa: F401, E402  rewrites dict params → inline maps
    import cognee_community_hybrid_adapter_falkor.register  # noqa: F401, E402  registers falkor
    import cognee  # noqa: E402

    storage_path = os.environ["SYSTEM_ROOT_DIRECTORY"]

    try:
        await cognee.prune.prune_data()
        await cognee.prune.prune_system(metadata=True)

        print("✓ Cognee database reset")
        print(f"  - Graph store:  FalkorDB at {os.getenv('GRAPH_DATABASE_URL', 'localhost')}:{os.getenv('GRAPH_DATABASE_PORT', '6379')}")
        print(f"  - Vector store: FalkorDB at {os.getenv('VECTOR_DB_URL', 'localhost')}:{os.getenv('VECTOR_DB_PORT', '6379')}")
        print(f"  - System path:  {storage_path}")

    except Exception as e:
        print(f"✗ Error resetting cognee: {e}")
        raise


def main():
    print("Resetting Cognee database...\n")

    db_dir = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        ".cognee",
        ".cognee_system",
        "databases",
    )
    confirm_reinitialize(db_dir)

    load_dotenv()
    asyncio.run(initialize_cognee())


if __name__ == "__main__":
    main()
