# Manually written vs AI-generated tests

Compare the hand-written tests in `tests/` with the tests the generator agent wrote in
`tests/ai-generated/` for the same features. Fill in the measured values after running the
agents (see [AI-AGENTS.md](AI-AGENTS.md)). The "Manual" column describes this suite as it is.

## Same feature, both ways

Pick one feature both cover, e.g. uploading a ZIP and creating a project (manual: TC-ACT-02,
TC-POM-01), and paste a short excerpt of each here.

## Comparison

| Criterion | Manual (this suite) | AI-generated | Notes |
| --- | --- | --- | --- |
| Time to write | (your estimate, hours) | (agent run time, minutes) | |
| Number of tests for the feature | | | |
| Passed on first run | | | |
| Needed the healer | n/a | yes / no, how many fixes | |
| Locator style | Role/label first, CSS and XPath where shown on purpose, all in page objects | (role / text / CSS / XPath?) | |
| Uses page objects and fixtures | Yes (8 page classes, custom fixtures) | | |
| Test data | Unique users, JSON/CSV files, API setup | (hard-coded?) | |
| Assertions per test | | | |
| Edge cases covered | Validation, wrong credentials, 401/404/422, mocked errors | | |
| Readability (1–5) | | | |
| Maintainability: change one locator | Change one line in one page class | | |
| Flakiness over 5 runs | | | |

## Conclusion

Write 1–2 paragraphs: where the AI was faster, where its tests were weaker (for example
duplicated locators, no page objects, fixed test data), and where a person still had to review
or fix the result.
