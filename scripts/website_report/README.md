# Weekly website report

Every Sunday night, an email from Client Services sums up how pointercreek.com did that week, using Microsoft Clarity data. It covers:

- visitors and visits;
- pages viewed and time on the site;
- contact and form pages opened;
- visits from ChatGPT and other AI tools, and bots;
- where visitors came from;
- the most viewed pages, and the first page people landed on (getting traction or leaving);
- devices and countries;
- site health;
- the before-and-after effect of website changes.

Each week runs Monday to Sunday and is compared with the week before.

## How it works

- `.github/workflows/website-report.yml` runs:
  - **every evening** at about 7 PM Eastern, to save that day's Clarity numbers (Clarity only keeps the last 1–3 days);
  - **Sunday** at about 8 PM Eastern, to send the email, with a backup run about 2 hours later.
- The numbers are saved in a **private Azure Storage container**, because this repository is public.
- The workflow signs in to Azure **without a stored password**: Azure trusts only this repository's `main` branch runs (GitHub OIDC).
- The email is sent with Microsoft Graph by the app registration "PCWM Website Report". An Exchange access policy lets it send **only** as clientservices@pointercreek.com.
- The Actions log is public, so the script prints only what it did. It never prints numbers or email addresses.
- Each day is collected once and each week is sent once. Uses 4 of Clarity's 10 daily API calls.

## One-time setup

1. In **Azure Cloud Shell (PowerShell)**, as an admin, run [`setup_azure.ps1`](setup_azure.ps1). It does all of this:
   - creates the app with the GitHub trust;
   - adds the Exchange policy and grants Mail.Send;
   - creates the private storage;
   - saves the GitHub secrets.
2. If it couldn't save the secrets, add them by hand under **Settings → Secrets and variables → Actions**:

| Secret | What |
|---|---|
| `CLARITY_API_TOKEN` | Clarity → Settings → Data Export → API token |
| `REPORT_RECIPIENTS` | who gets the email, comma-separated (@pointercreek.com only) |
| `REPORT_TENANT_ID` | printed by the setup script |
| `REPORT_CLIENT_ID` | printed by the setup script |
| `REPORT_STORAGE_ACCOUNT` | printed by the setup script |

3. Test it: **Actions → Weekly website report → Run workflow**, choose `test-email`, and type the address that should get the test. The subject starts with `[Test]`.

## Website changes

To see whether a change helped, add it to [`site_changes.json`](site_changes.json). The next emails show before against after.

```json
[
  {"date": "2026-12-15", "description": "New homepage headline", "page": "/index.html"}
]
```

## Run by hand

`Actions → Weekly website report → Run workflow` offers four actions:

- `sample-email`: the layout with made-up numbers, to one address (no Clarity call; nothing saved);
- `test-email`: one tagged copy of this week's real report to one address;
- `collect`: save today's numbers now;
- `send-now`: send this week's email to everyone now.

Locally, from `scripts/`:

```bash
pip install -r website_report/requirements.txt pytest
python -m pytest -q website_report/tests
python -m website_report preview --data ./report-data --out report.html   # from numbers saved in a local folder
```

## Turn it off

To turn it off, disable the workflow (**Actions → Weekly website report → ⋯ → Disable workflow**) or delete it. The Azure pieces can stay; nothing else uses them.
