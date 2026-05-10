# Contributing to memex

memex is early personal infrastructure. The author uses it daily and
publishes the source under Apache 2.0 because the wire-format patches and
provider-agnostic MCP plumbing are genuinely useful upstream. If you fork
it, please read the source — and assume that response time on issues and
pull requests will be measured in days or weeks, not hours.

## Filing issues

- **A bug you hit on first install** — please file. Include the output of
  `docker compose ps`, the relevant excerpt from `docker compose logs -f
  memex-mcp`, and your `.env` with any secrets stripped. The most common
  cause of breakage is a version drift in one of the upstream pieces
  (Cognee, FalkorDB, cognee-mcp), and that information localises it
  quickly.
- **A feature you want** — please file with a concrete use case. The
  bias is to keep the surface area small and let new behaviour land in
  Cognee proper where possible.
- **A security issue** — please *do not* open a public issue. Email Art
  Harol or contact via the channel listed in your fork's `SECURITY.md` if
  one exists. Coordinated disclosure preferred.

## Pull requests

PRs welcome on the surface that memex actually owns:

- `bin/memex` — the shell CLI
- `scripts/seed.py` — the bulk-seed driver
- `scripts/_falkor_patch.py` — the in-process compatibility shim
- `docker-compose.yml`, `Dockerfile.mcp` — the service stack
- `README.md` and other documentation

Changes inside Cognee, FalkorDB, or `cognee-mcp` should go upstream to
those projects. If the patch in `scripts/_falkor_patch.py` becomes
unnecessary because the underlying gap has been fixed upstream, please
file a PR that removes it.

Before opening a PR:

1. Run `docker compose up -d` and `bin/memex status` against a clean
   `.cognee/` to confirm the stack still comes up.
2. If the change touches the MCP boundary, run a manual `cognify` +
   `search` cycle via `bin/memex add` / `bin/memex search` and confirm
   the round-trip still works.
3. Update the README if the change affects user-visible behaviour.

## Conventions

- **Language**: Australian English in prose (organised, behaviour,
  defence). American spellings in code identifiers stay as-is — do not
  rename `initialize()` to `initialise()`.
- **Commit messages**: imperative present tense ("Add x", "Fix y", not
  "Added x" / "Fixes y"). One commit per logical change.
- **Style**: no comments explaining what the code does — well-named
  identifiers carry that load. Comments are for *why* something is
  non-obvious (a workaround for a specific bug, a hidden invariant,
  behaviour that would surprise a future reader).
- **Dependencies**: pure stdlib for `bin/memex`; everything else can pull
  from PyPI. Don't add a dependency unless you can name what it bought
  you and what alternative you tried first.

## License

By contributing you agree that your contributions will be licensed under
the same Apache License 2.0 that covers the rest of the project.
