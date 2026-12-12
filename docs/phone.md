# Using Needful on your phone (Android and iPhone)

The phone opens the same pages as the laptop, over Tailscale. The laptop must be on and running Needful.
Only your own devices can reach it: Tailscale Serve is private to your tailnet (never use Funnel, which is public).

## One-time setup (about 10 minutes)
1. Make a **personal** Tailscale account (not the work one). Install Tailscale on the laptop and sign in.
   Install it on the phone and sign in to the **same** account.
2. In the Tailscale admin console (login.tailscale.com > DNS): turn on **MagicDNS** and **HTTPS Certificates**.
3. On the laptop, in PowerShell: `tailscale serve --bg 8765`
   then `tailscale serve status`. It must say "(tailnet only)". If it says "Funnel on", run `tailscale funnel reset`.
4. Note the name it prints, like `laptop.tail1234.ts.net` (no https://, no port).
5. In the project folder, create `config.local.yaml` (this file is never overwritten by the zip):
   ```yaml
   server:
     extra_hosts: ["laptop.tail1234.ts.net"]
   activitywatch:
     enabled: true
   ```
   Restart Needful.
6. On the phone, with Tailscale connected, open `https://laptop.tail1234.ts.net`.
   - iPhone (Safari): Share > Add to Home Screen.
   - Android (Chrome): menu > Install app / Add to Home screen.

## Notes
- Do not share the laptop node or log in with a colleague's account: anyone on your tailnet can reach the page.
- iPhone has no app-time tracker. For an iPhone user, phone time comes from the journal only.
- If the page says "bad host", the name in `config.local.yaml` does not match exactly.
