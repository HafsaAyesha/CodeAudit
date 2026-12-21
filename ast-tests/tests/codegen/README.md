# Codegen

`codegen-recorded.spec.ts` (in this folder) is written exactly in the form Codegen produces (raw
`getByRole`/`getByLabel` calls in one test, no page objects). **It is a placeholder:** record your
own with the steps below, paste it into that file, and keep screenshots of the Inspector as
evidence for the report. It then also serves as the "before" side of the comparison with the
page-object tests.

To record again (the app and backend must be running, see ../../README.md):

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
