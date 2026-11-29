# CodeAudit user manual

CodeAudit checks Python repositories for defects, architecture violations and coding-standard
problems, and helps you fix them with your own AI provider key. This manual walks through the
application in the order you'll use it.

The live application is at <https://codeaudit-seven.vercel.app>.

1. [Create an account and log in](#1-create-an-account-and-log-in)
2. [Add a repository](#2-add-a-repository)
3. [Create a project](#3-create-a-project)
4. [Configure the project](#4-configure-the-project)
5. [Run a scan](#5-run-a-scan)
6. [Review findings](#6-review-findings)
7. [Fix findings with AI](#7-fix-findings-with-ai)
8. [Profile and settings](#8-profile-and-settings)

## 1. Create an account and log in

Open the site and choose **Create an account**. Enter your full name, email and a password
twice. The password must be at least 8 characters and include a letter and a number. You don't
need a GitHub account to sign up.

![Register](images/01-register.png)

Log in with your email and password. After five failed attempts in a row the account is locked for
15 minutes.

![Log in](images/02-login.png)

If you forget your password, choose **Forgot password?**, enter your email and follow the link
in the email you receive. The link works once and expires after 30 minutes. **Request a new reset
link** sends a fresh one.

![Reset your password](images/03-forgot-password.png)

## 2. Add a repository

A project scans either a GitHub repository or a ZIP archive you upload.

**Upload a ZIP archive.** Open **Profile and Settings → Local repositories**, give the repository
a name and choose the ZIP file. The archive must contain at least one `.py` file, and may hold up
to 500 Python files and 50 MB once extracted. Uploading a new archive to an existing repository
adds a version: scans always use the current version, and only the current archive is kept.

![Local repositories](images/14-settings-local-repositories.png)

**Connect GitHub.** Open **Profile and Settings → GitHub** and choose **Authorize GitHub App**.
GitHub asks which repositories CodeAudit may read; once you agree, your repositories are listed
with their visibility and default branch. **Revoke Authorization** disconnects GitHub again.

![GitHub](images/14-settings-github.png)

> On the current deployment the GitHub App isn't registered yet, so this tab says GitHub
> integration isn't configured and the button is disabled. Uploaded repositories work as usual.

## 3. Create a project

**Projects** lists your projects with their latest scan. Choose **New Project**.

![Projects](images/04-projects.png)

Name the project and pick its source: a GitHub repository and branch, or a local repository you
uploaded. The source can't be changed afterwards; changing the branch keeps the scan history.

![New project](images/05-new-project.png)

A project can be deleted from the list while no scan is running.

## 4. Configure the project

**Settings** in the project sidebar opens **Project settings**, which controls what a scan checks. Changes apply
to the next scan. Each tab can be restored to its defaults.

**Architecture.** Define layers, map repository folders to them, and tick which layers may depend
on which. Any other import between layers, and any dependency cycle, is reported as an architecture
violation.

![Architecture](images/13-project-settings.png)

**Analysers and rules.** Turn analysers and individual rules on or off, search rules by ID or name,
and override a rule's severity.

![Analysis rules](images/13-project-settings-analysis-rules.png)

**Quality thresholds.** Set the limits used by the SE standards checker: function and file size,
complexity, nesting, parameters, duplication and which items need docstrings.

![Quality thresholds](images/13-project-settings-quality-thresholds.png)

**Exclusions and PR comments.** Exclude paths or glob patterns (`.git`, `venv`, `.venv` and
`__pycache__` are excluded by default and can be removed). For GitHub projects you can also have
scan results posted as pull request comments.

![Exclusions and PR comments](images/13-project-settings-exclusions-and-pr-comments.png)

## 5. Run a scan

The project **Dashboard** shows the latest scan, open findings by analyser, what changed since
the previous scan, and recent scans.

![Dashboard](images/06-dashboard.png)

Choose **Start Scan**. A full scan analyses the whole repository. For GitHub projects, a
diff-aware scan analyses only the files changed in an open pull request or between two
revisions; uploaded repositories are always scanned in full. You can pick which analysers run.

![Start a scan](images/07-start-scan.png)

**Scans** shows the running scan's progress per analyser, and the history of all scans with their
new, fixed and open counts. You can leave the page while a scan runs.

![Scans](images/08-scans.png)

## 6. Review findings

**Findings** lists the findings of a scan. Filter by severity, status, category, analysis source
and file, and sort by any column. Findings stay identified across scans, so a finding you've
ignored stays ignored.

![Findings](images/09-findings.png)

Select a finding to open its details: the rule, the location and a code excerpt, which analysers
reported it, its history across scans, and, for ML findings, the classifier's confidence and
evidence. **Ignore** hides a finding from the open list; **Reopen** brings it back.

![Finding details](images/10-finding-details.png)

**Export** downloads the filtered findings, the code-quality report, the architecture-conformance
report or a scan summary as CSV or JSON.

## 7. Fix findings with AI

AI fixes use your own provider key. Add one first under
**Profile and Settings → AI providers** (Gemini, OpenAI or Anthropic). CodeAudit checks the key
before saving it and stores it encrypted; you can choose the model and remove the key at any time.

![AI providers](images/14-settings-ai-providers.png)

On **Findings**, tick up to 10 findings and choose **Request AI Fix**. Without a verified key the
button stays disabled and tells you to add one.

![Selecting findings](images/11-select-findings.png)

**AI Fixes → Fix Suggestions** shows each proposed change as a diff with an explanation of why it
fixes the finding. Suggestions don't touch your repository. Tick the ones you want and choose
**Validate Selected**.

![AI fixes](images/12-ai-fixes.png)

**Validation and Delivery** re-runs the analysers on the patched code and gives each fix a
verdict: whether the target finding is resolved and whether any new findings appeared. Approve
the fixes you accept, then deliver them as a GitHub pull request (GitHub projects) or download
them as a patch with instructions for applying it.

If you upload a new version of a local repository, scan it again before requesting fixes, so the
fixes match the current code.

## 8. Profile and settings

**Profile and Settings → Profile** lets you change your name and email, change your password,
pick the theme, set the default findings filters, log out, and delete your account. Deleting the
account removes your projects, repositories, scans and keys, and isn't possible while a scan or
fix is running.

![Profile](images/14-settings-profile.png)
