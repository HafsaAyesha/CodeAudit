# Codegen

`codegen-recorded.spec.ts` (in this folder) is a real Codegen recording made on 23 Dec 2026 with

```bash
npx playwright codegen --target playwright-test --viewport-size 900,800 http://127.0.0.1:4174/login
```

The steps: type a wrong password and click Log In, assert the error text (Inspector "Assert text"
tool), open Forgot password and assert its heading ("Assert visibility" tool), go back, open
Create an account and assert its heading. The steps and assertions are exactly what Codegen wrote;
only the test name, the `@codegen` tag and "start signed out" were added by hand. The Inspector
screenshot is `docs/4-final-report/screenshots/22-codegen-inspector.png`.

To record again (first run `npm run mock-backend`, and the frontend on port 4174 with `VITE_API_PROXY=http://127.0.0.1:4600`):

```bash
cd ast-tests
npx playwright codegen http://127.0.0.1:4174/login
```

1. A browser window and the Playwright Inspector open side by side.
2. Click and type in the app as a user would; the Inspector writes the matching code live.
3. Use the Inspector's toolbar to add assertions (visible, text, value) by clicking elements.
4. Copy the generated code into `codegen-recorded.spec.ts` in this folder.

Take screenshots of the Inspector window with recorded code for the report.

Useful options:

- `--target=javascript` writes plain Playwright library code instead of a test.
- `--device="Pixel 7"` records with a phone screen.
- `--save-storage=.auth/codegen.json` saves the session after you log in, and
  `--load-storage=.auth/codegen.json` starts the next recording already logged in.
- `-o tests/codegen/my-recording.spec.ts` saves the code straight to a file.
