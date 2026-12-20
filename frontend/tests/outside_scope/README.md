# Vitest suites outside the 30% integration scope

Project configuration (M2), scans (M7), AI fixes and providers (M4), and the dashboard, triage,
export and ML evidence parts of the findings page (M3, M13, M9). Moved here unchanged from
`src/`; they still run with `npm test` and `npm run test:outside-scope`. See
`docs/testing/README.md`.
