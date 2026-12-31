# Playwright MCP

MCP (Model Context Protocol) lets an AI use a real browser through tool calls. The AI does not guess
what the page looks like: it reads a text snapshot of the page and clicks elements from it.

`ast-tests/.mcp.json` sets up two servers:

| Server | Command | Used for |
| --- | --- | --- |
| `playwright` | `npx @playwright/mcp@latest --browser chromium` | Letting an AI use a browser in general |
| `playwright-test` | `npx playwright run-test-mcp-server` | The planner, generator and healer agents |

Both use Playwright's own Chromium (`npx playwright install chromium`).

## Recorded session (30 December 2026, `playwright` server)

Goal: see what the login form does with an invalid email.

| # | Tool call | Playwright code the server ran |
| --- | --- | --- |
| 1 | `browser_navigate` to `/login` | `await page.goto('http://127.0.0.1:4174/login');` |
| 2 | `browser_type` "not-an-email" in Email | `await page.getByRole('textbox', { name: 'Email' }).fill('not-an-email');` |
| 3 | `browser_type` "Secret123" in Password | `await page.getByRole('textbox', { name: 'Password' }).fill('Secret123');` |
| 4 | `browser_click` on Log In | `await page.getByRole('button', { name: 'Log In' }).click();` |
| 5 | `browser_snapshot` | (reads the page) |
| 6 | `browser_close` | `await browser.close();` |

Part of the snapshot from step 5, showing the result:

```yaml
- textbox "Email" [invalid] [required] [ref=e62]: not-an-email
- alert [ref=e73]: Please enter a valid email address.
- textbox "Password" [required] [ref=e67]: Secret123
- button "Log In" [active] [ref=e68] [cursor=pointer]
```

**Result:** the form marks the email as invalid and shows an error.
