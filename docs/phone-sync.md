# Phone data sync, automatic (Syncthing)

Goal: the phone's ActivityWatch data reaches the laptop by itself, so you stop copying files.
Nothing here is installed for you. Every install is your decision, and you can stop after any step.

## Read this first (2 risks)

1. **The Android Syncthing app changed hands.** The official Syncthing Android app was discontinued in December 2024.
   The maintained one is **Syncthing-Fork**, whose development moved to new maintainers, and its Google Play status is unclear.
   Install it only from the official F-Droid page (package `com.github.catfriend1.syncthingfork`) and update it from there.
   Never use a mirror or a loose APK. If you would rather not trust it, stop here and keep copying the file by hand.
2. **Your phone data holds every app and page you opened.** Share it only between your own two devices (personal Tailscale account),
   never through a cloud folder, and keep the phone encrypted with a screen lock (still to be confirmed).

## The design (so every setting has a reason)

- **One direction.** The phone is **Send Only**, the laptop is **Receive Only**. The laptop never writes back to the phone.
- **Only the phone's own folder.** On the laptop the Syncthing folder is `S:\ActivityWatchSync\<phone name>` (for you `oneplus_nord_5`),
  not `S:\ActivityWatchSync`. The laptop's own `dark-shadow` folder (its ActivityWatch data) therefore never leaves the laptop.
- **No `-wal` or `-shm` files.** They are the old database's change log. Copying them separately was what made the last import silently stale.
  An ignore list on the phone keeps them out.
- **Private connection.** Both devices already have Tailscale, so Syncthing connects over it directly. Turn off global discovery
  and relays, so no public server sees the connection.
- **Import is automatic.** Needful already runs `aw-sync` every 15 minutes while the app is open, and the background task runs it
  every 3 hours. The Status page shows whether the file arrived and when.

## Part 1: Laptop (about 10 minutes)

1. Install Syncthing. In PowerShell: `winget install -e --id Syncthing.Syncthing` (or download it from syncthing.net).
2. Start it so it opens in the background: Win+R, `shell:startup`, make a shortcut there to `syncthing.exe` and add
   `--no-console --no-browser` to the shortcut's Target (after the path). Then double-click the shortcut once.
3. Open `http://127.0.0.1:8384` in the browser. It must say the address is 127.0.0.1 (this computer only).
   Actions, Settings, GUI: set a user name and a password. This page can read your synced files, so it must not be open.
4. Actions, Settings, Connections: untick **Global Discovery**, untick **Enable Relaying**, untick **NAT traversal**.
   Keep **Local Discovery** off too.
5. Actions, Show ID: keep that window for Part 3.

**SEE:** the page loads on 127.0.0.1, asks for the password next time, and the three Connections boxes are off.

## Part 2: Phone (about 10 minutes)

1. Confirm the phone is encrypted and has a screen lock (Settings, Security).
2. Install **Syncthing-Fork** from the official F-Droid page (see the risk above). Open it and allow the permissions it asks for
   (all-files access is needed to read the ActivityWatch folder).
3. In the Syncthing-Fork settings turn off **Global Discovery** and **Relaying**.
4. Find the ActivityWatch folder on the phone: ActivityWatch app, Sync settings shows the sync folder.
   Inside it is a folder named after the phone (`oneplus_nord_5`). That inner folder is the one to share.
5. Add a folder in Syncthing-Fork: path = that inner folder, **Folder Type = Send Only**, and give it the label `aw-phone`.
6. Folder, Ignore patterns, paste these three lines:
   ```
   *.db-wal
   *.db-shm
   *.db-journal
   ```
7. Open Tailscale on the phone and read the laptop's Tailscale name (or its 100.x address).

## Part 3: Pair them (about 5 minutes)

1. On the phone: Devices, add device, scan or type the laptop's Device ID from Part 1 step 5. For the address use
   `tcp://<laptop Tailscale name or 100.x address>:22000` (not "dynamic").
2. On the laptop page, accept the phone when it asks. Edit the phone device: set the address to
   `tcp://<phone Tailscale name or 100.x address>:22000`.
3. On the laptop, accept the folder offered by the phone. Set its **path to `S:\ActivityWatchSync\oneplus_nord_5`** and
   **Folder Type = Receive Only**.
4. Wait for "Up to Date" on both sides.

**SEE:** `S:\ActivityWatchSync\oneplus_nord_5\<long id>\test.db` appears, and there is no `test.db-wal` or `test.db-shm` beside it.
Do not press **Revert Local Changes** on a Receive Only folder: it deletes files.

## Part 4: Check it end to end

1. Open Needful, Status, **Sync phone data now**. The phone sync folder row says when the newest file changed.
2. Use the phone for a few minutes, then in the ActivityWatch app on the phone open Sync and run it once, if the app has such a button.
   Wait a minute, then press the Status button again: the newest phone event should be newer.
3. From now on the Status page warns in amber when the phone file has not changed for 36 hours.

## If something is off

- **Stays "Disconnected":** both devices need Tailscale running, the addresses in Part 3, and port 22000 not blocked by a firewall prompt (allow it for private networks).
- **Phone file not changing:** the ActivityWatch app on the phone only updates its sync file when its sync runs. Open the app and run Sync.
- **The laptop shows "Out of Sync" or "Locally changed":** the folder is probably `S:\ActivityWatchSync` instead of the phone's own folder. Fix the path, do not revert.
- **Newest data still missing after an import:** the recent events may still be in the `-wal` log on the phone, which the ignore list keeps off the laptop.
  Opening the ActivityWatch app on the phone for a minute lets it flush them to the main file.
