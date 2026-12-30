# Codegen: how to record

`08-codegen-recorded.spec.ts` is still a placeholder. Replace it with your own recording.

1. Start the backend (see `ast-tests/README.md`).
2. In a first terminal, start the app from the `frontend/` folder:

   ```bash
   npm run dev -- --host 127.0.0.1 --port 4174 --strictPort --bypass-lock
   ```

3. In a second terminal, start Codegen from the `ast-tests/` folder:

   ```bash
   npm run codegen
   ```

   Chrome and the Playwright Inspector open. The Inspector writes code as you click and type.
4. Record this flow: enter a wrong email and password, click **Log In**, then use the Inspector's
   "Assert text" button on the error message, then open **Create an account**.
5. **Take a screenshot of the Inspector window** for the report.
6. Copy only the recorded `test(...)` block over the one in `08-codegen-recorded.spec.ts`. Keep the
   `test.use({ storageState ... })` line above it: it makes the test start signed out.
7. Check it: `PW_CHANNEL=chrome npx playwright test 08-codegen --project=setup --project=chromium`
