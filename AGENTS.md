# Instructions for coding agents

Read these before you change any code in this repository:

1. [docs/architecture/LAYERED_ARCHITECTURE.md](docs/architecture/LAYERED_ARCHITECTURE.md):
   the strict four-layer architecture, its dependency rules and its approved exceptions. It is
   mandatory. Every new file belongs to one approved layer, and every import points down.
2. [docs/architecture/MODULE_LAYER_MAPPING.md](docs/architecture/MODULE_LAYER_MAPPING.md):
   where each of the 13 SRS modules lives in each layer.
3. [CODEAUDIT_CONTEXT.md](CODEAUDIT_CONTEXT.md): project state, decisions and open items.

The SRS, then the SDS, then the mockups decide what to build. Don't add features or
dependencies they don't call for, and never weaken an architecture test to make a change pass.

Before pushing, run both architecture suites:

- `cd backend && uv run pytest tests/architecture`
- `cd frontend && npx vitest run tests/architecture`
