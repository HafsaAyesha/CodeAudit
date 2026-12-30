# Playwright and AI: MCP, planner, generator and healer

## What was run (23 December 2026)

The three agents were run against the real CodeAudit app through the `playwright-test` MCP
server (`npx playwright run-test-mcp-server`, Playwright 1.66.0, 92 tools). Claude (Opus 5.5)
acted as each agent: it followed the agent's instructions in `.claude/agents/` and used only the
MCP tools listed there. All 50 tool calls and their answers are in
[mcp-session-log.jsonl](mcp-session-log.jsonl). Screenshots: `23-mcp-server.png`,
`24-ai-planner.png`, `25-ai-generator.png`, `26-ai-healer.png` in `docs/4-final-report/screenshots/`.

| Agent | What it did | Result |
| --- | --- | --- |
| Planner | `planner_setup_page` with the seed test, then 10 browser calls to explore New Project and Profile, then `planner_save_plan` | `specs/codeaudit-settings.plan.md`: 3 scenarios with steps and expected results |
| Generator | For each scenario: `generator_setup_page`, every step run live in the browser (click, type, verify), `generator_read_log`, `generator_write_test` | 3 tests in `tests/ai/generated/` (TC-AI-02…04); all 3 passed on the first run, and 5 repeated runs (15 runs) had no failures |
| Healer | One generated test was broken on purpose (`Save Changes` changed to `Update Profile`). `test_run` showed 1 failure, `test_debug` paused on the error with a page snapshot, `browser_generate_locator` gave `getByRole('button', { name: 'Save Changes' })`, the test was edited and `test_run` passed again | Fixed in 1 debug cycle (4 tool calls) |

What the generator left out: two plan checks had no matching verify tool ("Create Project button
is disabled" and "Current Password field is marked invalid"), so the generated tests do not
assert them. One test uses a full URL (`http://127.0.0.1:4174/settings/profile`) and one expects
the fixed name "AST session" from the setup user.

## How to run them again

Everything is set up in this folder; these steps need an AI coding client (Claude Code, VS Code
with Copilot, or another MCP client) on your own computer. The mock backend starts by itself.

Files:

- `.mcp.json`: two MCP servers.
  - `playwright-test` (`npx playwright run-test-mcp-server`): the server the three agents use.
  - `playwright` (`npx @playwright/mcp@latest`): the general Playwright MCP server, which lets
    an AI open a browser and click, type and read pages through tool calls.
- `.claude/agents/playwright-test-planner.md`, `…-generator.md`, `…-healer.md`: the agent
  definitions, made with `npx playwright init-agents --loop=claude --project=chromium`.
  (For VS Code use `--loop=vscode` instead.)
- `tests/ai/seed.spec.ts`: the page the agents start from (already logged in, on Projects).
- `specs/`: where the planner saves plans. `tests/ai/generated/`: where the generator saves tests.

## 1. Playwright MCP

1. Open `ast-tests/` in Claude Code (it reads `.mcp.json`; approve the servers when asked).
2. Ask, for example: *"Using the playwright MCP server, open http://127.0.0.1:4174/login,
   log in with … and tell me which links are on the Projects page."*
3. Screenshot the tool calls (`browser_navigate`, `browser_snapshot`, `browser_click` …) and
   the browser window for the report.

## 2. Planner agent

Prompt: *"Use the playwright-test-planner agent to make a test plan for the Local Repositories
settings page and for creating a project from an uploaded ZIP. Use tests/ai/seed.spec.ts as the seed."*

It explores the running app and saves a Markdown plan in `specs/` (scenarios, steps, expected
results). Keep the plan file and a screenshot of the agent working.

## 3. Generator agent

Prompt: *"Use the playwright-test-generator agent to turn specs/<plan>.md into tests in
tests/ai/generated/."*

It replays each scenario in a real browser and writes one `.spec.ts` per scenario. Run them:

```bash
npx playwright test tests/ai/generated --project=setup --project=chromium
```

Keep the generated files unchanged (except what the healer fixes) so the comparison is fair.

## 4. Healer agent

Make a test break on purpose, then let the healer fix it:

1. In a copy of a generated test, change a locator, e.g. `getByRole('button', { name: 'Upload' })`
   to `getByRole('button', { name: 'Upload ZIP' })`.
2. Run it and save the failure output.
3. Prompt: *"Use the playwright-test-healer agent to fix the failing tests in tests/ai/generated/."*
4. It reruns the test, inspects the page, edits the locator and reruns until it passes (or
   marks the test as fixme if the app itself is wrong).
5. Keep the diff (`git diff`) and the before/after run output for the report.

## 5. Then

Compare the results in [AI-COMPARISON.md](AI-COMPARISON.md).
