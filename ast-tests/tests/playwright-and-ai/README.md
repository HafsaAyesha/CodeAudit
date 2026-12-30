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
npm run test:ai        # on macOS 12: PW_CHANNEL=chrome npm run test:ai
```

They check validation that happens in the browser, so they do not need the backend or Docker.

## How these files were made

On 30 December 2026, Claude Code (Claude Opus 5.6) followed the three agent definitions and called the
tools of the `playwright-test` MCP server directly from a script. The agents were not started by
name in Claude Code. To run them that way, and to take screenshots for the report, open `ast-tests/`
in Claude Code, approve the MCP servers and use these prompts:

1. **Planner:** "Use the playwright-test-planner agent to plan tests for the forgot-password page. Use
   project ai, seed tests/playwright-and-ai/00-seed.spec.ts, and save the plan in tests/playwright-and-ai/."
2. **Generator:** "Use the playwright-test-generator agent to turn that plan into tests in
   tests/playwright-and-ai/. Use project ai."
3. **Healer:** change a locator in a generated test so it fails, then: "Use the
   playwright-test-healer agent to fix the failing test in tests/playwright-and-ai/."
