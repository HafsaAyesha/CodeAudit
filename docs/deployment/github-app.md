# Registering the CodeAudit GitHub App

CodeAudit reads repositories and opens fix pull requests through its own GitHub App (SRS SI-1).
You register the App once. Its settings are then given to the backend as environment variables.

You'll need the public URL of the frontend (for example `https://codeaudit-seven.vercel.app`), written
as `FRONTEND_URL` below. For local development, use `http://localhost:5173`.

## 1. Create the App

Open <https://github.com/settings/apps/new>. To own the App under an organization instead, use
**Organization settings → Developer settings → GitHub Apps → New GitHub App**.

| Field | Value |
|---|---|
| GitHub App name | `CodeAudit` (it must be unique on GitHub, so add a suffix if the name is taken) |
| Homepage URL | `FRONTEND_URL` |
| **Callback URL** | `FRONTEND_URL/api/github/callback` |
| Expire user authorization tokens | ✅ (default) |
| **Request user authorization (OAuth) during installation** | ✅ checked |
| Enable Device Flow | ☐ unchecked |
| **Setup URL** | leave empty (it is replaced by the callback URL when the option above is checked) |
| **Redirect on update** | ✅ checked |
| Webhook → Active | ☐ **unchecked** (CodeAudit does not use webhooks; refresh is manual) |

### Repository permissions (SI-1.4)

Set only these three. Leave every other permission at **No access**.

| Permission | Access |
|---|---|
| Contents | Read and write |
| Metadata | Read-only (selected automatically) |
| Pull requests | Read and write |

Leave organization and account permissions at **No access**, and subscribe to no events.

**Where can this GitHub App be installed?** Choose **Any account** if other people will use your
deployment. Choose **Only on this account** if only you will use it.

Click **Create GitHub App**.

## 2. Collect the credentials

On the App's settings page:

1. Copy the **App ID** (a number) and the **Client ID** (it starts with `Iv`).
2. The App's **slug** is the last part of its public URL. For example, `https://github.com/apps/codeaudit-hafsa` has the slug `codeaudit-hafsa`.
3. Under **Client secrets**, click **Generate a new client secret** and copy it.
4. Under **Private keys**, click **Generate a private key**. A `.pem` file downloads.

## 3. Give them to the backend

Set these environment variables on the `api` and `worker` services on Railway ([railway.md](railway.md)).

```
GITHUB_APP_ID=123456
GITHUB_APP_SLUG=codeaudit-hafsa
GITHUB_APP_CLIENT_ID=Iv23li...
GITHUB_APP_CLIENT_SECRET=...
GITHUB_APP_PRIVATE_KEY="-----BEGIN RSA PRIVATE KEY-----\nMIIE...\n-----END RSA PRIVATE KEY-----\n"
FRONTEND_URL=https://codeaudit-seven.vercel.app
```

`GITHUB_APP_PRIVATE_KEY` is the whole content of the `.pem` file. Either paste it with its real
line breaks, if your host allows multi-line values, or replace each line break with `\n` as
shown above. Keep the key secret, and never commit it.

## 4. Try it

Log in to CodeAudit and open **Profile and Settings → GitHub → Authorize GitHub App**. GitHub asks
you to pick the account and repositories, and then to authorize CodeAudit. You come back to the
GitHub tab with the connection card and your repositories listed.

To change which repositories CodeAudit can see later, use **Manage repository access on GitHub**,
then click **Refresh**.
