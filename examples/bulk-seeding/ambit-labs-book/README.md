# Example seed source: ambit-labs book

This directory is a reference *bulk-seed source* for memex. It treats the
[Ambit Systems](https://github.com/ambit-systems/ambit-labs) doctrine book —
29 chapters in 7 parts plus appendices A–H — as one body of prose to load
into memex's persistent memory in a single pass.

memex's normal interface is the MCP `remember` / `recall` tools, called by
agents at prompt time. Bulk seeding is the one-off escape hatch for when
you already have a pile of files and want them in memory before the first
agent session starts — without pasting them into chat by hand.

Use this directory as a template for seeding your own collection of
files.

## Configuration

`memex.toml` declares:

- The seed root (an absolute path outside this repo, so the private
  manuscript is never bundled into the public memex package).
- Glob patterns for inclusion and exclusion.
- Chunking strategy (H2 section boundaries by default).
- Canonical terms (entities to reify in the graph) and banned terms
  (vocabulary discipline).

## Workflow

From the memex repository root, with the stack running:

```bash
# Seed the files into memex's memory (one shot — agents read from it
# afterwards via MCP).
hatch run -p examples/bulk-seeding/ambit-labs-book ingest

# Re-seed after the files change on disk (prunes the prior copy first).
hatch run -p examples/bulk-seeding/ambit-labs-book reindex

# Debug-query the seeded content directly (everyday queries should go
# through MCP from an agent, not via this CLI).
hatch run -p examples/bulk-seeding/ambit-labs-book query "every passage that uses 'admissibility' alongside a constitutional clause reference"
```

(The per-source `pyproject.toml` is intentionally a thin wrapper around
`scripts/seed.py`. See the top-level memex CLI for the everyday
interface.)

## Privacy note

`root = "~/Workspace/ambit-systems/ambit-labs/book"` points at a private
repo on the author's filesystem. If you fork memex and want to keep this
example, either symlink your own files into place or change `memex.toml`
to point at something you have access to. The book's content is **not**
bundled with memex.
