# Follow Engine

A local Python and Streamlit app that imports Instagram accounts from a spreadsheet, queues follows and likes in your signed-in Chrome profile through OpenCLI, and tracks progress in SQLite. It works independently of the Discovery Engine and can read its spreadsheet exports.

## Windows setup

1. Install Python 3.12, Node.js LTS, and Google Chrome. Select **Add python.exe to PATH** in the Python installer.
2. Run `setup.bat` from the project folder. It creates `.venv`, installs the Python dependencies, and creates `config/follow.local.yaml`.
3. Run `setup-opencli.bat`. It installs OpenCLI and the read-only check for accounts you already follow.
4. Install the OpenCLI extension in the Chrome profile you use for Instagram, then sign in to the account you want to use. The manual guide has the extension link. [Manual setup guide](SETUP-GUIDE.md)
5. Run `start-all.bat` to open **Follow** and **Live monitor**. In **Settings**, enter your Instagram handle without the `@`, then select **Check Chrome** on the **Follow** page.
6. Put an Excel or CSV file with Instagram handles or profile URLs in `input/`. Select **Load sheets** on the **Follow** page. You can preview the queued run from a terminal in the project folder:

   ```powershell
   .\.venv\Scripts\python.exe follow.py run --dry-run
   ```

For setup with Claude Code, open it in this folder and say *"Set up the Follow Engine using SETUP.md"*. [Claude Code setup](SETUP.md)

For daily operation, monitoring, and exports, see the [workflow guide](WORKFLOW.md).

## How it works

- **Input:** any .xlsx / .csv in `input/`.
  - The Instagram column (links or handles) is found automatically.
  - *Company*, *Company ID* and *Tier* columns are used when present.
  - A Discovery Engine export works as is: its "Instagram Follow List" tab is used, and on the Companies tab only rows whose Instagram status is **Found** are used.
- **Action:** OpenCLI (`npm install -g @jackwener/opencli`) in the user's own signed-in Chrome.
  - Per account: open the profile and check "already following?" (read only), wait, follow, wait, like 2–3 recent posts.
- **Safety:** the same as the add-on.
  - Daily, hourly and follow caps.
  - Active hours, random waits.
  - A refusal when Chrome is signed in to the wrong account.
  - A 48 h cooldown on any Instagram warning.
  - A stopped run resumes its likes.
- **Tracker:** `data/follow.db`. Exports:
  - `output/follow_list_<date>.csv/.xlsx`: the columns `handle, url, company_id, company_name, tier, status, likes, followed, last, note`, written after every sheet load that adds accounts. A Discovery Engine export (company_id, company, tier, instagram_status, instagram_url ...) comes out as exactly that list (Found only, VIP first).
  - `output/follow_tracker_<date>.xlsx`: everything plus the actions log.

## Files

| | |
|---|---|
| `setup.bat` | Python venv + packages; creates `config/follow.local.yaml` |
| `setup-opencli.bat` | checks Node.js, installs OpenCLI and the read-only `igfollow state` plugin |
| `start-all.bat` | daily start: starts the app and opens both pages (Follow + Live monitor) |
| `start.bat` | the app at http://localhost:8503: three pages in the sidebar, **Follow**, **Live monitor** and **Settings** (edit the handle, caps, likes per account, every random wait, hours and safety values; saved per PC in `follow.local.yaml`, only the differences from the team values) |
| `monitor.bat` | opens the **Live monitor** page (http://localhost:8503/monitor), starting the app first if needed: current account and step, wait countdown, today vs. every cap, queue, recent actions, log, and every limit and random wait (reads `data/follow.live.json`, written by the runner). `follow.py monitor` is a text-only version of it. |
| `follow.py` | command line: `sync`, `doctor`, `install-check`, `status`, `run [--dry-run --max-accounts N --hours H]`, `stop`, `requeue`, `skip`, `clear-queue`, `clear-cooldown`, `export`, `convert`, `monitor` |
| `config/follow.yaml` | team settings (owner): caps, waits, hours, sheet options; `ui.allow_limit_changes: false` locks the Settings page limits |
| `config/follow.local.yaml` | per person, not shared: `expected_username`, optional OpenCLI `profile` / `command` |
| `follow/opencli_plugin/` | the read-only "already following?" OpenCLI command |
| `tests/` | offline tests (OpenCLI faked): `.venv\Scripts\python -m pytest -q` |

## For the owner

- **Handing it out.** Give each teammate this folder plus their own sheet (their slice).
  - Don't include `.venv`, `data`, `output`, `input` contents or `config/follow.local.yaml`; the `.gitignore` already leaves them out of git.
  - Zipping the folder from a fresh copy is enough.
- **Limits.** Set the team caps, waits and hours in `config/follow.yaml` before handing it out.
  - Teammates can change them per PC on the Settings page. Raising a cap shows them a warning.
  - To stop that, set `ui: allow_limit_changes: false`.
  - Values in a teammate's `follow.local.yaml` override them, so ask them not to add caps there.
- **One Instagram account per PC.** Caps are counted per tracker (`data/follow.db`), not per Instagram account.
- **OpenCLI location.** `opencli.command: auto` finds the npm-installed OpenCLI and starts it with `node` directly.
  - If OpenCLI lives elsewhere (on your own PC it is the `OpenCli/` checkout), set it in `follow.local.yaml`, e.g. `command: ["node", "E:/.../OpenCli/dist/src/main.js"]`.
- **Status filter.** `sheet.only_status: [Found]` only applies to sheets that have the engine's Instagram status column. Set it to `[]` to follow every link in such a sheet.
