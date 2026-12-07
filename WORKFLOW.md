# Follow Engine – complete workflow

This page covers which file to double-click, in what order, and what to do each day, from the first setup to sending your results.

```
ONE TIME                         EVERY WORK DAY                                   WHEN ASKED
────────                         ──────────────                                   ──────────
setup.bat                        1. Open Chrome (your Instagram account)          Export / Follow list
setup-opencli.bat                2. start-all.bat  ─┬─ Follow page   (browser)    → send to the owner
follow.local.yaml (your handle)                     └─ Live monitor  (browser)
Chrome: OpenCLI extension        3. Check Chrome
Load your sheet                  4. Start follow  → it runs by itself
                                 5. Watch Live monitor; it stops by itself
```

---

## 1. The .bat files: what each one does

| File | When | What it does | Window |
|---|---|---|---|
| **setup.bat** | once (part 1) | Installs the Python part. Creates `config\follow.local.yaml`. | closes when done |
| **setup-opencli.bat** | once (part 2) | Installs OpenCLI and the read-only "already following?" check. | closes when done |
| **start-all.bat** | **every day** | Starts the Follow Engine and opens both pages in your browser: **Follow** and **Live monitor**. | black window (keep it open) + 2 browser tabs |
| start.bat | if you only want the Follow page | Starts the Follow Engine at http://localhost:8503. | black window (keep it open) + 1 browser tab |
| monitor.bat | any time | Opens the **Live monitor** page (http://localhost:8503/monitor). Starts the Follow Engine first if it isn't running. | browser tab |

The Follow Engine has three pages, listed in the **sidebar** on the left:
- **Follow** (http://localhost:8503): load sheets, Check Chrome, Start/Stop follow, the account table, exports.
- **Live monitor** (http://localhost:8503/monitor): what is happening right now. It updates by itself every 2 seconds.
- **Settings** (http://localhost:8503/settings): change your Instagram handle and every limit. See section 3b.

Rules for the windows:
- The **black start.bat window** keeps the Follow Engine working. Minimise it; don't close it.
- The **browser tab** can be closed at any time. Open http://localhost:8503 again to come back.
- **Live monitor** only watches. Close the tab whenever you like.
- **A follow run keeps going** when you close the browser tabs. To end a run, press **Stop follow** on the Follow page, or **Stop the run** on Live monitor.

---

## 2. One-time setup (about 15 minutes)

Do this once per PC. You can also let Claude do it: open Claude Code in the folder and say *"Set up the Follow Engine using SETUP.md"*.

1. Install **Python 3.12** (tick **Add python.exe to PATH**), then double-click **setup.bat**.
2. Install **Node.js LTS**, then double-click **setup-opencli.bat**.
3. In **Chrome**, in the profile signed in to the Instagram account you follow **from**, install the **OpenCLI** extension: https://chromewebstore.google.com/detail/opencli/ildkmabpimmkaediidaifkhjpohdnifk
4. Put in your Instagram handle. Either type it in the yellow **Instagram handle not set** box on the Follow page, or use **Settings → Instagram handle**.
5. Double-click **start.bat**. Under **Your sheet**, add your Instagram sheet, then press **Load sheets**.
6. Do the first test run in step 4 of section 3, with **Max accounts = 2**.

All the details and fixes are in [SETUP-GUIDE.md](SETUP-GUIDE.md).

---

## 3. Every work day

### Step 1: Open Chrome
- Open Chrome in **the profile signed in to your Instagram account**.
- Check instagram.com shows you signed in.
- Keep Chrome open the whole time a run is going. Minimising it is fine.

### Step 2: Double-click `start-all.bat`
A black window opens (minimise it, but keep it open), then two browser tabs:
- **Follow** at http://localhost:8503. This is where you control everything.
- **Live monitor** at http://localhost:8503/monitor. It shows what is happening, updated every 2 seconds.

You can also switch between the pages in the sidebar on the left.

### Step 3: Check Chrome
In the Follow Engine, press **Check Chrome**. You want the green **"Ready: Chrome is signed in to @your_handle."**

If it isn't green:
- **Extension not connected:** open `chrome://extensions` and make sure **OpenCLI** is on.
- **Signed in as someone else:** switch Chrome to your account.
- **Anything else:** see [SETUP-GUIDE.md](SETUP-GUIDE.md), Troubleshooting.

### Step 4: Start following
1. **Max accounts**:
   - First time ever: **2**.
   - Normal days: **0**. Zero means "until a daily limit or the end of active hours".
2. **Stop after hours**: normally **0** (no limit). Set e.g. **2** if you must leave in 2 hours.
3. Press **Start follow**.

The **Running** box appears. If the run can't start (cooldown, outside active hours, wrong account), it ends at once, and the reason shows under the numbers and in the monitor.

### Step 5: Let it run, and watch Live monitor
For each account, the engine does this by itself in your Chrome:

```
open the profile → already following it? ──yes──► mark "Already following", skip (nothing sent), short wait
                                         └─no───► look at the profile  5–20 s
                                                  FOLLOW
                                                  wait                 20–90 s
                                                  LIKE post 1
                                                  wait                 15–60 s
                                                  LIKE post 2 (sometimes 3)
                                                  ── wait before the next account 4–12 min ──
```

What the **Live monitor** page shows:
- **Running / Not running**, with a **Stop the run** button.
- **Right now:**
  - **Step:** Opening profile, Following, Liking, Waiting …
  - **Account:** the account being worked on, with company, tier and a link to the profile.
  - **Following from:** the Instagram account Chrome is signed in to.
  - During a wait, a **countdown bar**, e.g. "Waiting 6 min 05 s more · before the next account (until 10:49:17)".
- **Today:** follows, actions (follows + likes) and the last 60 minutes, each against its limit with a bar, plus active hours. A red box appears if a cooldown is on.
- **Queue:** how many accounts are queued, done, requested, already followed, skipped or need review.
- **Recent actions** and the **run log**.
- **Limits and random waits in force:** a table of every limit and wait range set by the owner.

**Long waits are normal and on purpose.** They keep the account safe. Don't use Instagram on that account in another tab while a run is going.

### Step 6: The run ends by itself
It stops when:
- a **daily limit** is reached (default 10 follows or 30 actions a day): *"daily follow cap reached (10/10); it continues tomorrow"*
- **active hours** end (default 09:00–18:00, Mon–Sat)
- **Max accounts** or **Stop after hours** is reached
- the queue is finished: *"all accounts done"*
- **Instagram shows a warning**. The engine then pauses everything for 48 hours (cooldown).

With the default limits that is about **8–10 accounts a day**, which takes about 1.5–2 hours.

To stop it yourself: press **Stop follow** (Follow page) or **Stop the run** (Live monitor). It finishes the step it is on, then stops. A stopped account resumes its likes next time.

### Step 7: End of the day
- Check the **Follow accounts** table:
  - Filter by status, e.g. **Needs review**.
  - For Needs review accounts: open the profile, look, then use **Requeue or skip accounts**.
- Close the black windows and Chrome, **after** the run has ended (Live monitor shows **Not running**).

Next day: go back to step 1. Progress is saved, so it continues where it stopped.

---

## 3b. Changing limits, waits and hours (Settings page)

Open **Settings** in the sidebar, or click **Change limits, waits and hours** on the Follow or Live monitor page. Everything on it can be changed:

| Setting | Team value | What it means |
|---|---|---|
| Instagram handle | – | The account you follow from. Chrome must be signed in to it. |
| Follows per day | 10 | New follows per day. |
| Actions per day | 30 | Follows + likes per day. |
| Actions per rolling hour | 8 | When reached, the run waits, then continues. |
| Likes per account | 2–3 | A random number in this range. 0 = follow only. |
| Look at the profile before following | 5–20 s | Random wait. |
| From the follow to the first like | 20–90 s | Random wait. |
| Between two likes | 15–60 s | Random wait. |
| Before the next account | 4–12 min | Random wait. The longest one, on purpose. |
| After a skipped profile | 20–60 s | Random wait, when you already followed it. |
| Active hours and days | 09:00–18:00, Mon–Sat | Runs only inside these. |
| Cooldown after an Instagram warning | 48 h | Nothing runs for this long. |
| Stop after errors in a row | 3 | Safety stop. |

How it works:
- Change the values, then press **Save settings**. Sliders set a *from–to* range, and every wait is random inside it.
- Each field's **?** shows the team value.
- Changes are saved **for this computer only**, in `config\follow.local.yaml`.
- A run that is already going keeps its old limits. Changes apply from the **next** run.
- Impossible combinations are refused with a message, for example *actions per hour* lower than 1 follow + the most likes.
- Under the form, **Different from the team values on this computer** lists what you changed. **Reset limits to the team values** undoes it (your handle stays).
- If you set a daily limit **higher** than the team value, a warning appears. Higher limits mean more risk of an Instagram block. Ask the owner first.
- If the owner locked the limits, the fields are greyed out; only the handle can be changed.

---

## 4. Sending results to the owner

| What | How | File |
|---|---|---|
| **Follow list** (all accounts and their status) | Press **Follow list (CSV)** above the table | `follow_list_<date>.csv`: handle, url, company_id, company_name, tier, status, likes, followed, last, note |
| **Full tracker** (accounts + every action with its time) | Press **Export follow tracker**, then **Download** | `follow_tracker_<date>.xlsx` (also saved in `output\`) |

Send whichever the owner asked for, e.g. at the end of each week.

---

## 5. Getting a new sheet

1. In the Follow Engine, under **Your sheet**, add the new file (or copy it into the `input` folder).
2. Press **Load sheets**.
   - New accounts are added to the queue. Accounts you already did keep their status, and nothing is followed twice.
   - A new follow list is saved in `output\` (`follow_list_<date>.csv` + `.xlsx`).
   - A full Discovery Engine export works as is: only accounts marked **Found** are used, VIP first.
3. Loaded the wrong file?
   1. Delete it from the `input` folder.
   2. Use **Loaded the wrong sheet? → Clear queue**.
   3. Press **Load sheets** again.

---

## 6. If something goes wrong

| You see | Do this |
|---|---|
| Red box *Cooldown after an Instagram warning* (on either page) | Nothing runs for 48 h. **Don't clear it. Tell the owner.** |
| *Outside active hours* | Normal. Start again during active hours. |
| *daily ... cap reached* | Normal. It continues tomorrow. |
| *Chrome is not ready* / *extension not connected* | Open Chrome in the right profile, check the OpenCLI extension is on, then press **Check Chrome**. |
| *Chrome is signed in to @x, but ... expects @y* | Switch Chrome to your Instagram account. |
| Accounts in **Needs review** | Open the profile and look, then use **Requeue or skip accounts**. |
| Browser page gone | Open http://localhost:8503. If that fails, run **start.bat** again. |
| *Port 8503 is already in use* | The Follow Engine is already running in another black window. Use that one. |

More in [SETUP-GUIDE.md](SETUP-GUIDE.md), Troubleshooting.

---

## 7. Rules

- **One PC per Instagram account**, and only this tool following on that account.
- Use the owner's limits unless the owner tells you otherwise. Change them only on the **Settings** page, and never edit `config\follow.yaml`.
- Never clear a cooldown yourself.
- Automated following is against Instagram's terms. The engine keeps the risk low but cannot remove it.

---

## For the owner: the full loop

```
Discovery Engine export (Found accounts)  →  split per teammate (Tier / slice)  →  send each person the Follow Engine folder + their sheet
        ↑                                                                                            │
        └── merge results ←  teammates send Follow list / Follow tracker  ←  daily runs (section 3) ──┘
```

1. Export from the Discovery Engine. The `company_id, company, tier, ... instagram_status, instagram_url` file works as is.
2. Give each teammate a different slice. **One Instagram account per PC.**
3. Before sharing, set the team limits in `config\follow.yaml`. Teammates can change them per PC on the Settings page. To stop that, set `ui: allow_limit_changes: false`. Share the folder without `.venv`, `data`, `output`, `input` files or `config\follow.local.yaml`.
4. Teammates set up once (SETUP.md with Claude, or SETUP-GUIDE.md), then follow section 3 every day.
5. Collect their **Follow list** / **Follow tracker** files.
