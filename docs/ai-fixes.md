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
