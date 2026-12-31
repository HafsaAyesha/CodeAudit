# Playwright and Artificial Intelligence

Everything for this lab section is in this folder. The number is the topic.

| File | Topic |
| --- | --- |
| `00-seed.spec.ts` | The page the agents start from: the login page, signed out |
| `01-playwright-mcp.md` | Playwright MCP: setup, and a recorded session |
| `02-planner-agent-test-plan.md` | Planner: the test plan it saved |
| `03-generator-agent-*.spec.ts` | Generator: one test for each of the four scenarios in the plan |
| `04-healer-agent-healed.spec.ts` | Healer: a broken test after it was fixed |
| `04-healer-agent-report.md` | Healer: the failure, the cause, the fix and the rerun |
| `05-comparison-manual.spec.ts` | The same four scenarios written with page objects |
| `05-comparison-manual-vs-ai.md` | Comparison of manual and AI-generated tests |

Two things must stay outside, because the tools only look for them there: `ast-tests/.mcp.json`
(MCP servers) and `ast-tests/.claude/agents/` (planner, generator and healer definitions).

## Run the tests

```bash
npx playwright test tests/playwright-and-ai
```

Run it from `ast-tests/`. Playwright starts the frontend and the mock backend, so Docker is not needed.
These tests run in the `chromium` project, which is logged in by default, so each file has a
`test.use({ storageState: { cookies: [], origins: [] } })` line to start signed out.

## How these files were made

On 30 December 2026, Claude Code (Claude Opus 5.6) followed the three agent definitions and called the
tools of the `playwright-test` MCP server directly from a script. The agents were not started by
name in Claude Code. To run them that way, and to take screenshots for the report, open `ast-tests/`
in Claude Code, approve the MCP servers and use these prompts:

1. **Planner:** "Use the playwright-test-planner agent to plan tests for the forgot-password page. Use
   project chromium, seed tests/playwright-and-ai/00-seed.spec.ts, and save the plan as
   tests/playwright-and-ai/06-forgot-password-plan.md."
2. **Generator:** "Use the playwright-test-generator agent to turn
   tests/playwright-and-ai/06-forgot-password-plan.md into tests in tests/playwright-and-ai/. Use project
   chromium, and copy the test.use line from the seed so each test starts signed out."
3. **Healer:** change a locator in a generated test so it fails, then: "Use the
   playwright-test-healer agent to fix the failing test in tests/playwright-and-ai/."
