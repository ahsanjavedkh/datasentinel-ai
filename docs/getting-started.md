# Getting started

This guide takes you from nothing to a running dashboard with live demo data in about
ten minutes. Commands are for **Windows PowerShell**; on macOS/Linux, use `python3`
and `source .venv/bin/activate` instead.

## 1. What you need

| Tool | Why | Check |
|---|---|---|
| Python 3.11 or newer | runs DataSentinel | `python --version` |
| Git | downloads the project | `git --version` |
| Node.js 20+ (optional) | only to change the dashboard's code | `node --version` |

The dashboard is already built and included, so Node.js is not needed to use it.

## 2. Download and install

```powershell
git clone https://github.com/ahsanjavedkh/datasentinel-ai.git
cd datasentinel-ai
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
Copy-Item .env.example .env
```

`.venv` is the project's own Python setup; nothing is installed system-wide.
`.env` holds your keys. It stays on your computer and is never uploaded
(it is listed in `.gitignore`).

Open `.env` in a text editor and replace both `change-me` values with any long random
text, for example a password-manager-generated one. The demo APIs use these values;
they are not real accounts.

## 3. Start everything

You need two terminals, both in the project folder.

**Terminal 1: demo shops and marketplaces**

```powershell
.\.venv\Scripts\python.exe -m datasentinel.mock_apis all
```

**Terminal 2: monitoring and the dashboard**

```powershell
.\.venv\Scripts\datasentinel.exe serve --demo --interval 1
```

Open **http://127.0.0.1:8000**.

In **VS Code**, open the folder and use **Terminal → Run Task… → DataSentinel: start
everything** instead: it starts both in their own panels.

To stop, press **Ctrl+C** in each terminal.

## 4. What you are looking at

- **Overview**: health of all connections, the integrity score, recent issues.
- **Connections**: one card per source → destination pair. You will see four:
  the fixed demo pair (always the same 13 problems) and three demo stores whose data
  changes every minute.
- **Integrity Checks**: every problem found, when it started and when it was fixed.
- **AI Investigator**: likely cause and fix of serious problems (offline playbook, or
  Claude if you add a key in **Settings**).
- **Test Runs** and **Reports**: every check, with CSV / JSON / text / JUnit downloads.

Wait a few minutes: issues appear, get fixed, and the score moves.
`http://127.0.0.1:8003/status` lists what the demo stores have actually broken right
now; the dashboard should show the same products.

## 5. Next steps

- [Connect your real shop and marketplace](connecting-real-apis.md)
- [How it works](how-it-works.md)
- [Configuration reference](configuration.md)
- Use it in CI without the dashboard: `datasentinel qa` or
  `datasentinel compare --fail-on high` (exit code 3 when the data fails the gate).

## Troubleshooting

| Problem | Fix |
|---|---|
| `datasentinel` is not recognized | Use `.\.venv\Scripts\datasentinel.exe`, or activate first: `.\.venv\Scripts\Activate.ps1` |
| Activate.ps1 "running scripts is disabled" | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, or call `.venv\Scripts\python.exe` directly |
| "address already in use" / port 8000-8003 | Another copy is still running: press Ctrl+C in its terminal, or close it |
| Connection test says HTTP 401 | The key in `.env` does not match: restart both terminals after editing `.env` |
| Dashboard shows "Could not run" for Gadget Hub | Expected now and then: that demo marketplace has short outages |
| Everything is "pending" | The first checks run within a minute; click **Check now** on a connection |

Check that everything works with one command (lint, all tests, live end-to-end runs):

```powershell
.\scripts\verify.ps1
```
