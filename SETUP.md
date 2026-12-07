# SETUP.md – automatic setup with Claude

## For the teammate (read this part)

1. Put the **Follow Engine** folder somewhere simple, e.g. `C:\Follow Engine`. Have your **Instagram sheet** (.xlsx or .csv) ready.
2. Open **Claude Code** in that folder. (Claude needs to run commands, so the plain claude.ai chat cannot do this.)
3. Type: **`Set up the Follow Engine using SETUP.md`**
4. Claude installs and checks everything it can. It stops and asks you only for the things it cannot do itself:
   - your Instagram handle
   - where your sheet is
   - the Chrome extension
   - signing in to Instagram
   - any Windows "Allow changes?" pop-ups

   At the end it shows a checklist of what is done and what is left for you.

Prefer to do it by hand? Follow [SETUP-GUIDE.md](SETUP-GUIDE.md) instead.

---

## For Claude (instructions)

You are setting up the **Follow Engine** on this teammate's Windows PC. The Follow Engine is a local Python/Streamlit app. It follows and likes Instagram accounts listed in a sheet, through OpenCLI in the user's own signed-in Chrome.

Work through the steps below in order:

- Run each check before acting, and skip any step that is already done. Running this file a second time must be safe.
- Explain each step to the user in one short line as you go. The user is not technical.

### Ground rules (do not break these)

- **The project folder** is the folder that contains this `SETUP.md`, `follow.py` and `setup.bat`. Run every command from there. Do not move or rename files.
- **Never start a real follow run.**
  - Do not run `follow.py run` without `--dry-run`.
  - Do not press **Start follow** in the app.
  - The first real run is the user's own decision, made after setup.
- **Do not edit `config/follow.yaml`.** It holds the owner's shared limits (caps, waits, hours).
  - Everything personal goes in `config/follow.local.yaml`.
  - Never add `caps`, `gaps`, `active`, `likes_per_account` or `safety` keys to the local file.
- **Never** run `follow.py clear-cooldown`, `requeue` or `skip` during setup.
  - Run `clear-queue` only in the one case Step 9 describes (the wrong sheet was loaded), and only after the user confirms.
- **Never sign in to Instagram, and never type or ask for a password.**
  - Signing in and installing the Chrome extension are manual steps for the user.
  - Do not try to control the browser.
- **The user's sheet is private customer data.**
  - Copy it into `input/`; never move or change the original.
  - Read only what you need: the headers and a few sample rows when the column is not detected.
  - Never send it, or any handle in it, to a website or online service.
- **Don't run the .bat files.** `setup.bat`, `setup-opencli.bat` and `start.bat` end with `pause` or keep running, so they would block your shell. Run the commands below instead.
- **Ask before installing software.** Ask once, before the first install (Python, Node.js or OpenCLI). Tell the user what will be installed and that Windows may ask them to click **Yes**.
- **If a step fails twice, stop that step.** Mark it as *manual* in the final report with the exact error, and carry on with the steps that don't depend on it.

**Shell notes.** Commands are written for **PowerShell**.

- In Git Bash, use forward slashes, e.g. `.venv/Scripts/python.exe follow.py status`.
- In PowerShell, call npm as `npm.cmd` (`npm.ps1` is often blocked by the execution policy).
- **After installing Python or Node.js** with winget, your shell does not see the new PATH. Start every later command with this refresh (shell state does not carry over between calls):
  ```powershell
  $env:Path = [Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User');
  ```

### Step 1 – Check the folder

```powershell
Test-Path follow.py, setup.bat, config\follow.yaml, config\follow.local.yaml.example, follow\opencli_plugin\state.js
```

All must be `True`. If not, you are in the wrong folder, or the folder is incomplete. Tell the user and stop.

### Step 2 – Python 3.12

**Check:**

```powershell
py -3.12 --version; python --version
```

- **Python 3.11 or newer found:** go on. Use `py -3.12` if it works, else `py -3`, else `python`.
- **Missing:**
  1. Ask the user, then run:
     ```powershell
     winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
     ```
  2. Refresh PATH and check again.
  3. If winget is missing or fails, it is **MANUAL**. Tell the user: "Install Python 3.12 from https://www.python.org/downloads/ and tick **Add python.exe to PATH** on the first screen. Then tell me when it is done."

### Step 3 – Virtual environment and packages

Skip creating the environment if `.venv\Scripts\python.exe` already exists.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

If pip fails, check the internet connection and retry once. If the user is behind a company proxy, it is **MANUAL** (they need their IT settings).

### Step 4 – Personal settings file

If `config\follow.local.yaml` does not exist:

```powershell
Copy-Item config\follow.local.yaml.example config\follow.local.yaml
```

The handle is filled in at Step 8.

### Step 5 – Offline self-test

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider
```

Expect every test to pass; it takes about 10 seconds. Nothing is sent anywhere, because OpenCLI is faked in the tests. If tests fail, show the user the failure summary. Mark it in the report as "tell the owner". Carry on.

### Step 6 – Node.js (20.18 or newer)

**Check:**

```powershell
node --version
```

- **Missing or older than v20.18:**
  1. Ask the user, then run:
     ```powershell
     winget install -e --id OpenJS.NodeJS.LTS --accept-package-agreements --accept-source-agreements
     ```
     Windows may show an admin prompt, which the user must accept.
  2. Refresh PATH and check `node --version` again.
  3. If winget is unavailable or fails, it is **MANUAL**. Tell the user: "Install Node.js LTS from https://nodejs.org/ with the default options, then tell me when it is done."

### Step 7 – OpenCLI and the "already following?" check

1. Install OpenCLI (refresh PATH first if you just installed Node):

   ```powershell
   npm.cmd install -g @jackwener/opencli
   ```

2. Check that the engine finds it:

   ```powershell
   .\.venv\Scripts\python.exe -c "from follow.opencli import find_opencli; print(find_opencli())"
   ```

   - **Expected:** `['...node.exe', '...\\npm\\node_modules\\@jackwener\\opencli\\dist\\src\\main.js']`.
   - **If it prints `['opencli']` or a path that is not `main.js`:**
     - Get the real location with `npm.cmd root -g`. The file is `<that folder>\@jackwener\opencli\dist\src\main.js`.
     - Add it to `config\follow.local.yaml`, using forward slashes:
       ```yaml
       opencli:
         command: ["C:/Program Files/nodejs/node.exe", "C:/Users/<name>/AppData/Roaming/npm/node_modules/@jackwener/opencli/dist/src/main.js"]
       ```
     - Use the real `node.exe` path from `(Get-Command node).Source`.

3. Install the read-only "already following?" OpenCLI command:

   ```powershell
   .\.venv\Scripts\python.exe follow.py install-check
   ```

   - **Expected:** `Installed: opencli igfollow state <user>` or `Already installed: ...`.
   - It needs no browser. If it fails, show the user the message and mark it **MANUAL – tell the owner**.

### Step 8 – Ask the user (manual input)

Ask these questions together in one message.

1. **"Which Instagram account will you follow from? (the handle, without @)"**
   - Write it into `config\follow.local.yaml`, changing only this line:
     ```yaml
     account:
       expected_username: "their_handle"
     ```
   - Lower-case, no `@`, no spaces. Keep the rest of the file as it is.
2. **"Where is your Instagram sheet? (drag the file into this chat, or paste its full path)"**
   - Copy it (do not move it) into `input\`.
   - If the owner already put a sheet in `input\`, show the file names and ask whether to use them.

### Step 9 – Load the sheet

```powershell
.\.venv\Scripts\python.exe follow.py sync
```

The output lists each file or tab with the column used and how many handles it found, then gives a total. Report the total to the user. When accounts were added, `sync` also writes the follow list (`output\follow_list_<date>.csv` + `.xlsx`, columns `handle,url,company_id,company_name,tier,status,likes,followed,last,note`). Tell the user where it is.

**If the total is 0:**

1. Look at the sheet's headers and 3 sample rows locally, for example:

   ```powershell
   .\.venv\Scripts\python.exe -c "import openpyxl,sys; wb=openpyxl.load_workbook(sys.argv[1], read_only=True); [print(ws.title, [c for c in r]) for ws in wb.worksheets for r in ws.iter_rows(max_row=4, values_only=True)]" "input\<file>.xlsx"
   ```

2. Find the column that holds Instagram links or handles.
   - If the header is unusual, add to `config\follow.local.yaml`:
     ```yaml
     sheet:
       column: "<exact header>"
     ```
   - Add `sheets: ["<tab name>"]` too if only one tab should be used.
   - Then run `sync` again.
3. If the sheet is a Discovery Engine export and only shows `... not marked Found ... left out`, the accounts in it aren't confirmed yet. Tell the user to ask the owner for a newer export. Do **not** change `only_status`.

If the user loaded the wrong file, delete the copy from `input\`. Then run `follow.py clear-queue` (allowed only in this case, and only after the user confirms), and `sync` again.

### Step 10 – Chrome and the OpenCLI extension (manual, user does it)

Tell the user, step by step:

1. "Open **Chrome** in the profile where you are signed in to **@their_handle** on instagram.com. If you are not signed in there, sign in now yourself."
2. "In that same Chrome profile, install the **OpenCLI** extension: https://chromewebstore.google.com/detail/opencli/ildkmabpimmkaediidaifkhjpohdnifk then click **Add to Chrome**."
3. "Keep Chrome open and tell me when it is done."

Then run the check:

```powershell
.\.venv\Scripts\python.exe follow.py doctor
```

Healthy output:

```
     OpenCLI command: ...node.exe ...main.js
OK   Chrome extension: Chrome extension connected
OK   'Already following?' check: installed (opencli igfollow state)
OK   Signed in as @their_handle
```

| Problem in the output | What to do |
|---|---|
| `FAIL Chrome extension: ... not connected` | The user opens `chrome://extensions` and checks that OpenCLI is enabled. Restart Chrome, then run `doctor` again. |
| `Signed in as @other (... expects @their_handle)` | Ask which one is right. Either the user signs Chrome in to the right account, or you fix `expected_username`. |
| `FAIL Instagram login` | The user signs in to instagram.com in that Chrome profile. Never do it for them. |
| Several Chrome profiles | Run `opencli profile list` (or `node <main.js> profile list`). Ask the user which profile is the Instagram one. Then run `... profile rename <contextId> work` and add `profile: work` under `opencli:` in `config\follow.local.yaml`. |
| `Could not start OpenCLI` | Go back to Step 7.2. |

`doctor` only reads. It is safe to repeat.

### Step 11 – Dry run (nothing is sent)

```powershell
.\.venv\Scripts\python.exe follow.py run --dry-run
.\.venv\Scripts\python.exe follow.py status
```

Show the user the first few accounts in the queue, how many fit today, and the active hours. "Outside active hours" is normal.

### Step 12 – Final report

End with this checklist. Fill in ✅ done, ⚠️ manual / left for the user, ❌ failed (with the error).

```
Follow Engine setup – <date>
[ ] Python + packages (.venv)
[ ] Self-test (N passed)
[ ] Node.js <version>
[ ] OpenCLI installed and found
[ ] "Already following?" check installed
[ ] Instagram handle set: @...
[ ] Sheet loaded: <file> – N accounts in the queue
[ ] Chrome extension connected (doctor)
[ ] Chrome signed in to the right account (doctor)
[ ] Dry run OK
```

Then tell the user what is next, in these words:

1. "Every day, double-click **start-all.bat**. It opens the Follow Engine (http://localhost:8503) and the live monitor. Keep the black window open. The full daily routine is in **WORKFLOW.md**."
2. "Press **Check Chrome** and look for the green *Ready* message."
   "To watch a run live (which account, which step, waits, limits), open **Live monitor** in the sidebar, or double-click **monitor.bat**."
3. "For your first run, set **Max accounts** to **2**, press **Start follow**, and watch Instagram. The waits of several minutes are normal."
4. "After that, use Max accounts **0** for normal runs. It stops by itself at the daily limit or at the end of active hours."
5. "If you see **Cooldown after an Instagram warning**, don't clear it. Tell the owner."
6. "Send the owner your results with **Export follow tracker**."

Also remind them of the rules:

- one PC per Instagram account
- don't change `config\follow.yaml`
- don't run other follow tools on the same account at the same time
