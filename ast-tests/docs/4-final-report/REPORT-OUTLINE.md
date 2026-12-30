# Final project report: outline and screenshot list

Use this outline for the final AST lab report. Each section says what to write and which
screenshot to take. Ready-made screenshots from the test run are in [screenshots/](screenshots/README.md); the HTML
report (`npm run report`) has a screenshot and a video for every other test.

1. **Title page**: project, course, team members, date.
2. **Introduction**: CodeAudit in two paragraphs (what it does, the 30% scope: M1, M5, M6, M8),
   and the goal of this lab.
3. **Application under test**: main pages with screenshots (Login, Projects, Local
   Repositories, Create Project, Dashboard, Findings, Finding details). Project files already
   has app screenshots in `Screenshots/`.
4. **Tools and setup**: Playwright 1.66, TypeScript, Node 24, Docker test stack; how to run
   (from `../../README.md`). Screenshot: terminal running `npm test`.
5. **Framework design**: folder layout, config projects, Page Object Model (class diagram of
   the 8 page classes), fixtures, test data. Screenshot: `pages/` in the editor.
6. **Playwright features, one subsection each**: for every row of the table in `../../README.md`,
   one short paragraph, a code excerpt and a screenshot of that test passing in the HTML
   report. Visual regression: show a baseline image and, if you can, a deliberate diff.
   Cross-browser: the report filtered by project. Responsive: phone and tablet screenshots.
7. **Codegen**: screenshot of the Inspector recording, and the generated script.
8. **CI/CD**: screenshot of the GitHub Actions run and its uploaded report artifact.
9. **Playwright and AI**: MCP, planner, generator, healer (from `../../tests/playwright-and-ai/README.md`), with
   screenshots of each agent working and the plan / generated test / healer diff.
10. **Comparison of manual and AI-generated tests**: from `../../tests/playwright-and-ai/05-comparison-manual-vs-ai.md`.
11. **Test case design**: summary of `../1-test-design/TEST-CASES.md` (full table in an appendix).
12. **Requirements Traceability Matrix**: `../1-test-design/RTM.md`.
13. **Test execution results and analysis**: `../2-results/RESULTS.md`, with the HTML report summary screenshot.
14. **Defects**: `../2-results/DEFECTS.md`, with the DEF-01 screenshot (squeezed Projects page on a phone).
15. **GitHub repository**: branch, pull request, commits; screenshots.
16. **Conclusion and lessons learned**.
17. **Appendices**: full test case table, config file.
