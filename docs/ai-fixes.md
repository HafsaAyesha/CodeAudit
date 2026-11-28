# AI fixes

CodeAudit never uses an LLM to find problems. An LLM is used only when a user asks for a fix,
with the user's own API key (FR3.22 to FR3.26, FR8.8, FR8.15, FR9.1 to FR9.6, FR18.1 to FR18.3).

## Provider keys

- Supported providers: Gemini, OpenAI and Anthropic. CodeAudit sets one model per provider
  (`GEMINI_MODEL`, `OPENAI_MODEL`, `ANTHROPIC_MODEL`).
- A key is checked with a free request for the configured model (`GET models/{model}`) before
  it is saved. It is stored Fernet-encrypted with `FERNET_KEY` and only its last four
  characters are ever shown.
- The first verified key becomes the default. Removing the default promotes another verified
  key, if any.
- A key the provider later rejects is marked Invalid ("Replace this key to use it again.").
  A used-up quota fails the fix but keeps the key Verified.

## What is sent

For each finding (at most 10 per request, Open findings of the latest completed scan, and for
local projects only a scan of the current version):

- the finding's rule, severity, message and evidence;
- the editable region: the enclosing function, or a window of whole statements (at most 120
  lines);
- the file's top-level imports (read-only);
- up to six short excerpts of definitions the region refers to, from the same file or from
  repository modules it imports (read-only).

The whole repository is never sent. For hardcoded-secret findings (CA-SEC-004) the string
literals on the finding's lines are replaced with placeholders before sending and restored in
the answer, so the secret itself never leaves CodeAudit.

## The answer

The model returns an explanation, optional new import lines and the complete new editable
region. CodeAudit rejects the answer as "No usable fix was returned" when the format is wrong,
nothing changes, the result is not valid Python, or a placeholder would leak. Because only the
region is replaced (plus validated import lines), a fix cannot change code outside the code it
was given. The stored suggestion keeps both the unified diff and the exact edit, which
validation (Milestone 9) applies.

## Failures and retries

| Provider result | Retried | Card | Key |
| --- | --- | --- | --- |
| Timeout (60 s), rate limit, 5xx, network error | once | Failed with the reason after the second failure | unchanged |
| Key rejected (401/403, Gemini API_KEY_INVALID) | no | Failed, links to AI Providers | Invalid |
| Quota used up | no | Failed, links to AI Providers | stays Verified |
| Unusable answer or refusal | no | Failed: "No usable fix was returned" | unchanged |

Every attempt is stored in `llm_requests` with provider, model, attempt, tokens sent and
received, response time and outcome. Uploading a new local version cancels unfinished
requests (FR3.19).

## Validation (MK9.2, FR9.7 to FR9.12, FR18.4, FR18.5)

- Ready fixes are selected on Fix Suggestions. Two fixes whose edited regions overlap in one
  file cannot be selected together ("These fixes change the same lines."). One validation runs
  per project at a time.
- The worker prepares a temporary copy of the scanned revision (Preparing), applies the
  selected fixes together (Applying fixes), then re-runs the analysers, rules and thresholds
  recorded for the scan on the changed files, with the whole repository indexed as context
  (Re-running CodeAudit analysis checks). Nothing in the repository is executed.
- The changed files are analysed before and after the change. A finding present only after
  is new. It is attributed to the fix whose changed lines (or added imports) contain it; if no
  fix contains it, every fix in that file fails.
- A fix passes when its target finding is no longer reported and it introduces no new
  finding. A fix that cannot be applied fails on its own (E9.10). An analyser error or the
  30-minute limit fails the run, and nothing can be approved (E9.12).
- Every verdict is stored in `validation_fixes` for evaluation (BO-7).

## Approval and delivery (FR9.13 to FR9.19, FR18.6, FR18.7)

- Only fixes that passed the latest validation can be approved; nothing is delivered without
  approval. Requesting a new fix or rejecting it clears its approval.
- GitHub projects: the user edits the suggested branch name and title. The branch must not
  exist (checked as the user types and again on submit). CodeAudit reads each changed file
  at the scanned commit, applies the approved fixes, and creates one commit on a new branch
  from that commit through the Git Data API, then opens a Pull Request into the project's
  branch. It never pushes to an existing branch. A GitHub error is shown with Retry and the
  fixes stay approved.
- Local projects: a unified diff against the scanned version, named
  `<project>_scan-<n>_fixes.patch`, applied with `git apply` (or `patch -p1`). It is kept with
  the delivery so it can be downloaded again. CodeAudit never changes local files.
- Delivered fixes cannot be regenerated, rejected or delivered again. Findings stay Open until
  a later scan no longer reports them.
