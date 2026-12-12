# Needful: what to do now (2026-12-11 night, fix zip after your first phone test)

Only the steps for THIS zip. What changed: (1) Save and analyse can no longer stack requests; (2) the laptop app now runs its due jobs
by itself every 2 minutes while it is open, so a phone action no longer waits for a restart; (3) the phone keeps its own log (Status tab);
(4) phone requests time out after 25 s instead of hanging; (5) the laptop logs each cloud sync's counts; (6) ActivityWatch is read only for days not read yet (plus one extra settled day); (7) adult and gambling site names are hidden, on laptop and phone data. Never paste a token or passphrase.

**1. Update.** DO: close the app (Ctrl+C in its PowerShell window). Drag the `needful` folder from `needful.zip` into `S:\CodeBase`, **Replace the files**.

**2. Deploy the cloud** (phone app files changed). DO (PowerShell): `powershell -ExecutionPolicy Bypass -File S:\CodeBase\needful\scripts\windows\deploy_worker.ps1`.
SEE: ends with your address, no red text.

**3. Start the app.** DO: `cd S:\CodeBase\needful`, `uv run needful`. Leave it open for the next steps.

**3b. First start after this update is slower once.** The app now remembers which days it has read from ActivityWatch. The first run reads the last 14 days once (a few minutes, in the background; Status shows "Reading ActivityWatch: day (i of n)"). After that it reads only today and days not yet settled, so **Sync phone data now** should take well under a minute. Tell me the time it takes.

**3c. Hidden sites.** DO: open Timeline and Week on the laptop once the first read has finished. SEE: no adult or gambling site names anywhere; such time shows as "hidden site" (area Everything else) with its minutes kept. Tell me if you still see a site name you did not want, and I add the word.

**4. Update the phone app.** DO: close the installed Needful fully (swipe it away), open it again, wait 10 seconds, open it once more.
SEE: Status tab has a "Phone log" box with a line "app opened".

**5. Repeated Save.** DO: Journal tab, write a few lines, press **Save and analyse** 4 or 5 times quickly.
SEE: the button greys out and says "Saved, waiting for the laptop" (or "Analysed" later); Status shows ONE Journal action, not several. Editing the text frees the button again.

**6. Airplane mode without restarting the laptop.** DO: airplane mode ON on the phone, press Save and analyse with new text, wait a minute, airplane mode OFF. Do NOT touch the laptop app.
SEE: within about 5 minutes Status says "Nothing waiting" and the Journal shows "Analysed" with the breakdown.
IF NOT: tell me the time you turned airplane mode off, then send the two logs below.

**7. The logs (always send them if anything looked wrong).**
- ONE file is enough now: the phone sends its own log to the laptop (within a minute or two of anything eventful), so `data\claude_logs.txt` holds both sides (lines starting `app.` are the laptop, `phone.` the phone). In a second PowerShell window: `cd S:\CodeBase\needful`, `uv run python scripts\claude_report.py`, then send `S:\CodeBase\needful\data\claude_logs.txt`.
- If the laptop was off or offline, the phone's last minutes may be missing from that file: also tap **Copy log** on the phone Status tab and paste it to me.

Tell me what you see at steps 5 and 6.
