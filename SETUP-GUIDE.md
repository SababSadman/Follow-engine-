# Follow Engine – setup guide

The Follow Engine follows Instagram accounts from your sheet and likes 2–3 of their recent posts. It works through your own Chrome, signed in to your own Instagram account. It runs slowly and within daily limits so the account stays safe.

You need:
- this **Follow Engine** folder
- your **Instagram sheet** (.xlsx or .csv), from the owner
- a **Windows PC** with **Google Chrome**
- the **Instagram account you follow from**, signed in to Chrome

Setup takes about 15 minutes, once. After that you only use **start.bat**.

> **Already set up?** The daily routine (which .bat to start, how a run goes, sending results) is in [WORKFLOW.md](WORKFLOW.md).

> **Have Claude Code?** Open it in this folder and type *"Set up the Follow Engine using SETUP.md"*. Claude does the steps below for you and asks only for the things you have to do yourself.

---

## Part 1: Python (once)

1. Copy the whole **Follow Engine** folder somewhere simple, for example `C:\Follow Engine`.
2. Install **Python 3.12** from https://www.python.org/downloads/.
   - On the first screen of the installer, tick **"Add python.exe to PATH"**.
   - Skip this if Python is already installed.
3. In the Follow Engine folder, double-click **setup.bat**.
   - It takes 2–5 minutes and ends with *"Python part done"*. Press a key to close it.
   - It also creates the file `config\follow.local.yaml` (used in Part 3).

## Part 2: OpenCLI (once)

OpenCLI is the free tool that lets the engine use your Chrome.

1. Install **Node.js LTS** from https://nodejs.org/. Keep all the default options.
2. Double-click **setup-opencli.bat**.
   - It installs OpenCLI and a small read-only check that answers "do I already follow this account?".
   - It ends with *"OpenCLI is ready"*.
3. Open **Chrome** in the profile that is signed in to the **Instagram account you follow from**.
4. In that same Chrome profile, install the **OpenCLI** extension from the Chrome Web Store: https://chromewebstore.google.com/detail/opencli/ildkmabpimmkaediidaifkhjpohdnifk
5. Go to instagram.com in that profile and make sure you are signed in to the right account.

> **Several Chrome profiles with the extension?** Open Command Prompt and run `opencli profile list`, then `opencli profile rename <id> work`. Then add `profile: work` under `opencli:` in `config\follow.local.yaml` (see the commented-out lines in that file). With only one profile you can skip this.

## Part 3: Your Instagram handle (once)

The easiest way: start the Follow Engine (**start.bat**) and type your handle in the yellow **Instagram handle not set** box, or on the **Settings** page. Or by hand:

1. Open `config\follow.local.yaml` with **Notepad** (right-click → Open with → Notepad).
2. Put the handle of the account you follow **from** between the quotes, without @:
   ```
   account:
     expected_username: "your_handle"
   ```
3. Save and close.

If Chrome is signed in to a different account, the engine refuses to start. That way it never follows from the wrong account.

## Part 4: Add your sheet

1. Double-click **start.bat**. A black window opens; leave it open. Your browser shows the Follow Engine at http://localhost:8503.
2. Under **Your sheet**, drop your Excel or CSV into **Add a sheet**, or copy the file into the `input` folder yourself.
3. Press **Load sheets**. A message shows how many Instagram accounts were found and which column was used.

What the sheet needs:
- One column with Instagram links (`https://www.instagram.com/name/`) or handles (`@name`). It is found automatically when its header is something like *Instagram*, *Handle*, *Username* or *Profile link*.
- Optional *Company* and *Tier* columns. Tier puts VIP accounts first.
- The sheet is only read, never changed. You can load it again at any time: accounts already in the queue keep their progress.

## Part 5: First run, step by step

Do these in order the first time.

1. **Check Chrome.** Press **Check Chrome**. You want the green *"Ready: Chrome is signed in to @your_handle"*. If not, see Troubleshooting.
2. **Dry run.** Shows what would happen; nothing is sent. Run it from Command Prompt in the folder:
   `.venv\Scripts\python follow.py run --dry-run`
   It lists the next accounts and how many fit today.
3. **Pilot: 2 accounts.**
   - Set **Max accounts** to `2` and press **Start follow**.
   - Watch Instagram. The engine opens each profile, follows it, then likes 2–3 posts, with random waits of several minutes. That is normal.
4. **Normal runs.**
   - Set **Max accounts** to `0` and press **Start follow**.
   - It stops by itself at the daily limit, at the end of active hours (09:00–18:00, Mon–Sat), or when you press **Stop follow**.
   - The run keeps going if you close the browser tab. **Don't close the black start.bat window or Chrome** while it runs.

Every account gets a status in the table: Queued, Done, Requested (private), Already following, Needs review or Skipped.

## Watching a run live: the Live monitor page

Open **Live monitor** in the sidebar, or go to http://localhost:8503/monitor. **monitor.bat** opens it for you, and **start-all.bat** opens it next to the Follow page. It updates by itself every 2 seconds and shows:

- **Running / Not running**, with a **Stop the run** button.
- **Right now:** the step (Opening profile / Following / Liking / Waiting), the account with company and tier, and the Instagram account you follow from.
- During a wait, a **countdown bar**: "Waiting 6 min 05 s more · before the next account".
- **Today:** follows, actions and the last 60 minutes, each against its limit, plus active hours and any cooldown.
- **Queue counts**, the **latest actions** and the **run log**.
- **Limits and random waits in force:** every limit and wait range in one table.

Closing the page never stops a run.

## Sending your results to the owner

- **Follow list:** press **Follow list (CSV)** above the table. Columns: `handle, url, company_id, company_name, tier, status, likes, followed, last, note`.
  - Each time **Load sheets** adds accounts, the same list is also saved in the `output` folder as `follow_list_<date>.csv` and `.xlsx`.
  - That is how a full Discovery Engine export becomes a follow list: only accounts marked **Found** are kept, VIP first.
- **Full tracker:** press **Export follow tracker**, then **Download**. It lists every account plus every action with its time.

Send the owner whichever they asked for.

## Rules

- **One PC per Instagram account.** The daily limits are counted on this PC. Two PCs using the same Instagram account would double them.
- **Limits:** the owner's team values are in `config\follow.yaml`. Don't edit that file.
  - If you need different limits, waits or hours, use the **Settings** page. It saves them for this PC only.
  - Don't go above the team values unless the owner says so.
- **Cooldown.** If Instagram shows any warning (blocked action, "try again later", challenge), the engine stops and waits 48 hours by itself. **Don't clear the cooldown. Tell the owner.**
- Don't run any other follow tool or extension on the same account at the same time.
- Automated following is against Instagram's terms. The engine keeps the risk low (slow, capped, stops at the first warning) but cannot remove it.

## Troubleshooting

| What you see | What to do |
|---|---|
| setup.bat: *Python was not found* | Install Python 3.12 and tick **Add python.exe to PATH**. Close the window and run setup.bat again. |
| setup-opencli.bat: *Node.js was not found* | Install Node.js LTS from nodejs.org. **Close the window**, then run setup-opencli.bat again. |
| start.bat: *Run setup.bat first* | Do Part 1. |
| *Could not start OpenCLI* | Run setup-opencli.bat again. If it still fails, tell the owner what it printed. |
| *Chrome extension: ... not connected* | Open Chrome in the right profile. Check that the OpenCLI extension is installed and enabled in `chrome://extensions`. Press Check Chrome again. |
| *Chrome is signed in to @x, but ... expects @y* | Sign Chrome in to the right Instagram account, or fix the handle in `follow.local.yaml`. |
| *The 'already following?' check is not installed* | Run setup-opencli.bat again. |
| *Load sheets*: nothing found | The sheet needs a column of Instagram links or handles. Close the file in Excel and try again. If the column has an unusual name, ask the owner to set `sheet.column`. |
| Loaded the wrong sheet | Remove the file from the `input` folder. Then use **Loaded the wrong sheet? → Clear queue** and press Load sheets again. |
| *Outside active hours* / *daily cap reached* | Normal. It continues during the next active hours or tomorrow. |
| *Cooldown after an Instagram warning* | Wait. Tell the owner. Don't clear it. |
| Some accounts show *Needs review* | Something was unclear. Open the profile and check it, then use **Requeue or skip accounts**. |
| *Port 8503 is already in use* | The Follow Engine is already open in another black window. Use that one, or close it first. |

## Useful commands (optional)

Run in Command Prompt inside the Follow Engine folder:

```
.venv\Scripts\python follow.py doctor          check OpenCLI, Chrome and the signed-in account
.venv\Scripts\python follow.py sync            load the sheets in the input folder
.venv\Scripts\python follow.py status          counts, today's usage, cooldown
.venv\Scripts\python follow.py run --dry-run   what would happen next (nothing is sent)
.venv\Scripts\python follow.py export          write the tracker to the output folder
.venv\Scripts\python follow.py convert         load the sheets and write the follow list (CSV + XLSX) to output
.venv\Scripts\python follow.py monitor         a text-only version of Live monitor, in this window
```
