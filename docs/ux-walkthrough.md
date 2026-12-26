# Needful UI walkthrough (QA run, 2026-12-17)

What this is: a hands-on test of the finished UI remodel, run with a headless browser against the local bench
(laptop http://127.0.0.1:8790, phone dev server http://127.0.0.1:8799, made-up data). Phone at 390x844 (touch),
laptop at 1400x850 and 800x900. No project file was changed except this one.

Bench note: the dev cloud had been restarted, so the laptop thought it had already sent its snapshots and its
command cursor (223) was ahead of the cloud's (95). The phone showed "Waiting for the laptop's first update" and
its taps were never read. I cleared two bench rows in the bench home (snapshot_state, sync cursor) so the normal
sync could run. This is a bench state, not a UI result, but see defect 13.

## 1. App summary as built

### Shared look and controls
- Font: Atkinson Hyperlegible, self-hosted, loaded on every page (font status "loaded", no failed requests).
- Light background is warm grey (#f3f4f1); Dark is warm charcoal (#1a1b1a). Both checked as computed colours.
- Theme button cycles Auto, Light, Dark (stored per device in localStorage needful.theme). The label always says what
  comes next ("Theme: dark. Tap for auto."). A hidden status line announces the change.
- Appearance block (Status page, phone and laptop): Theme (Auto/Light/Dark), Text size (Normal/Large/Larger; body
  16, then 18, then 20 px), "Short vibration when you mark something done" (Off/On). The chosen button shows a tick
  and aria-pressed.
- Day line: a real progress element under the title on Do ("0 of 2 answered today") and Learn ("0 of 10 done today").

### Phone app (hash routes)
- Shell: a 48 px top bar holding only the sync chip (links to Status; says Synced, "N waiting to send", Offline,
  Cloud unreachable, Token refused, Not set up). Bottom bar 56 px high: Do, Learn, Journal, More, plus the round
  theme button. More opens a menu above the bar: Week, Timeline, Review queue, Setup and About me, Learn preferences, Appearance, Status, Privacy ledger,
  Setup and About me. The More tab lights up on those pages; the menu closes on every page change.
- First run ("Set up this phone"): tab bar hidden, fields Owner token, Passphrase (both with Show/Hide) and optional
  Laptop address, one "Set up" button. A wrong token gives "The token was not accepted."
- #/do: day line, "Updated just now", a card if yesterday has no journal ("Write 16/12"), then one card per action:
  time and anchor, "45 min, Interview prep", why line, buttons Done / Not now / Not relevant. Finished state: "You
  are on track. Nothing needed today." After one action is answered, the remaining action takes the earliest free moment (by design, do.js gives the earliest anchor to the top priority), so lunch became "08:00, morning".
- #/learn: day line, then a vertical feed of posts: slot word ("Outside your areas"), a 4-segment indicator, title,
  source and date, three text slides and a quiz slide (swipe or arrow keys), "Read the original", a trust badge and a
  fold "Claims: ...", rating buttons Helped / Meh / No, Skip. Every card is open at any time; none waits for another. When all are done: "You have finished today's cards." and "Load more
  cards".
- #/journal: 14-day strip (48x53 targets, today marked, "has an entry" for days the phone holds), "Other day", a
  large text box, live counter "0 / 1000 words, 0 / 6000 characters", "Save and analyse".
- #/week: summary sentence, three progress bars per area with words ("behind by 28.6 h"), fold "Details" (table),
  "Where the time went", link to Review queue, "How did this week go?" with 1 to 5 buttons per area, Today so far,
  Recurring frustrations, Commitments.
- #/timeline: 5-day strip, table (Time, Activity, Area, Min, Source, Status), "Only the last few days are kept".
- #/status: one sentence first ("All connections look fine."), Sync now, Connections list (OK / ? with words), links
  to Setup, Review, Privacy, My model, Appearance block, folds Recent actions, System check, Phone log (Copy log,
  Clear log), "Set up again".
- #/about: Setup and About me, six step buttons, one form per step ("Step 1 of 6." text), "Save this step".
- #/review: explanation and "Nothing to review..." (empty state, no items in bench).
- #/privacy: five plain sentences, then one table per day (Sent to / What / Times / Size).
- #/model: three number boxes (48 px high), live total line, Save, "What it has learned", Reset (two-tap confirm),
  read-only trust tiers and Do settings.

### Laptop app
- 1400 px: a fixed left sidebar (208 px): Do, Learn, Journal, a More fold (Week, Timeline, Status, Review queue,
  Privacy ledger, My model, Setup and About me), and the theme button at the bottom. 800 px: the same items as a
  sticky top bar (49 px), "Skip to content" link first. The current page is marked; More is lit on its pages.
- Banner "Finish setup" on top of pages.
- / (Do): "0 of 2 answered today", action cards with Done / Not now / Not relevant, weekly summary line and link.
- /learn: day line, Snap / Flow view toggle, the same posts and quiz as the phone.
- /journal: day strip with "has an entry", Other day, text box, counter, "Save and analyse", Clear. Unsaved text plus
  a strip click gives a confirm dialog.
- /week (bars, Details fold, rating form with Save buttons), /timeline (strip, Show), /status (Appearance, Check
  system, Sync phone data now, Connections), /about (six summaries with Edit), /setup?step=1..6 (progress "n of 6",
  "Step n of 6: title", sticky bar Save and continue / Skip; step 6 "Save and finish"), /review (empty state),
  /privacy (two day tables), /model (three number boxes, live total, Save, reset with a tick box).
- /static/offline.html: "Laptop unreachable", what to do, "try again". Follows the stored theme (dark honoured) but
  has no theme button.

### Per-page record (measured; generated from the run data)

All pages: Atkinson Hyperlegible loaded, 0 console errors or warnings, 0 failed requests, bg rgb(243,244,241) in Light. "Ovf" = horizontal overflow. Every first-3 Tab stop had a 3 px solid focus outline.

Phone 390x844 (bars = progress elements; Dark and Larger also had no overflow on all 10 pages; 195 px wide: none)

| Route | h1 | Bars | Ovf | First 3 Tab stops |
|---|---|---|---|---|
| #/do | Do | 1 | no | sync chip, Do, Learn |
| #/learn | Learn | 1 | no | sync chip, Do, Learn |
| #/journal | Journal | 0 | no | sync chip, Do, Learn |
| #/week | Week ending 2026-12-16 | 3 | no | sync chip, Do, Learn |
| #/timeline | Timeline | 0 | no | sync chip, Do, Learn |
| #/status | Status and help | 0 | no | sync chip, Do, Learn |
| #/about | Setup and About me | 0 | no | sync chip, Do, Learn |
| #/review | Review queue | 0 | no | sync chip, Do, Learn |
| #/privacy | Privacy ledger | 0 | no | sync chip, Do, Learn |
| #/model | My model | 0 | no | sync chip, Do, Learn |

Laptop (Ovf at 1400 / 800; bars at 1400)

| Path | h1 | Bars | Ovf 1400 | Ovf 800 |
|---|---|---|---|---|
| / | Do | 1 | no | no |
| /learn | Learn | 1 | no | no |
| /journal | Journal | 0 | no | no |
| /week | Week ending 2026-12-16 | 3 | no | no |
| /timeline | Timeline for 2026-12-17 | 0 | no | no |
| /status | System status | 0 | no | no |
| /about | About me | 0 | no | no |
| /setup?step=1 | Your areas | 1 | no | YES 827px |
| /setup?step=2 | Targets and meaning | 1 | no | no |
| /setup?step=3 | Your routine | 1 | no | no |
| /setup?step=4 | Topics | 1 | no | no |
| /setup?step=5 | Your goal | 1 | no | no |
| /setup?step=6 | Devices | 1 | no | no |
| /review | Review queue | 0 | no | no |
| /privacy | Privacy ledger | 0 | no | no |
| /model | My model | 0 | no | no |
| /static/offline.html | Laptop unreachable | 0 | no | no |

Laptop first Tab stops: 1400 px: Do, Learn, Journal; 800 px: Skip to content, Do, Learn. Offline page: try again.

## 2. Steps walked and results

| # | Step | Expected | Observed | Result |
|---|---|---|---|---|
| 1 | Phone first run, tab bar | Hidden (body.first-run) | Class set, #tabs display none | PASS |
| 2 | First run Show/Hide | Each toggles its own field | Token and passphrase each flip to text and back; label Show/Hide | PASS |
| 3 | First run theme button | Present and usable | Button exists but is inside the hidden tab bar: not visible, cannot be clicked | FAIL |
| 4 | First run wrong token | Clear error | "The token was not accepted." under the form, chip "Not set up" (one 401 in console, expected) | PASS |
| 5 | Set up, wait 8 s | First sync | Chip "Synced", lands on #/do, tab bar appears | PASS |
| 6 | Phone 10 routes at 390 | Load, no overflow, no console errors | All 10 fine (0 errors, 0 failed requests, no overflow) | PASS |
| 7 | More menu, all 7 items | Opens, each item opens its page, menu closes, More lit | All correct; Esc and outside tap also close it; menu sits above the bar (ends 780, bar starts 787) | PASS |
| 8 | Laptop 17 pages at 1400 and 800 | Load, no errors | 0 console errors, 0 failed requests; only overflow is /setup?step=1 at 800 | FAIL (see defect 3) |
| 9 | Laptop nav | Sidebar wide, top tabs narrow | Sidebar at 1400, sticky top bar at 800, current page marked | PASS |
| 10 | Font on every page | Atkinson applied | Every page visited: font loaded, font-family starts with Atkinson | PASS |
| 11 | First 3 Tab stops | Visible outline | 3 px solid outline and :focus-visible on every page, both apps (offline page: "try again" has it too) | PASS |
| 12 | Dark theme, key pages | No overflow, dark colours | Phone and laptop: bg rgb(26,27,26), no overflow (except laptop 800 setup step 1) | PASS |
| 13 | Text size Larger | No overflow | Body 20 px; no overflow on phone (all 10 pages) or laptop (except 800 setup step 1: 837 px wide) | PASS |
| 14 | Phone at 195x600 (200% zoom) | No overflow | Do, Learn, Journal, Week, Status, About, Privacy, Model: scrollWidth 195 = width | PASS |
| 15 | Theme button cycle, phone and laptop | Auto, Light, Dark, Auto; survives reload | Cycles correctly; Dark persists after reload (and across pages on laptop); Auto removes the key | PASS |
| 16 | Appearance block, phone Status and laptop /status | Dark + Larger apply and persist | Both apply at once; ticks show Dark, Larger; persist after reload; reset works; vibration On/Off stored | PASS |
| 17 | Phone Do: tap Done | Day line moves, chip changes | Progress 0/2 to 1/2, text "1 of 2 answered today", card removed, chip "1 waiting to send" | PASS |
| 18 | Phone Do: answer the last one | Finished state | 2/2, "You are on track. Nothing needed today." | PASS |
| 19 | Chip after laptop reads commands | Back to Synced | Stayed "N waiting to send" (up to 16) until the laptop's next 4-minute round, then "Synced" | PASS (see defect 10) |
| 20 | Phone Journal: tap a day | Opens that day | Hash changes, text of that day loads, current day marked, no overflow | PASS |
| 21 | Phone Journal: type, tap another day, come back | Not lost or clearly handled | No dialog; draft is kept per day and comes back | PASS |
| 22 | Laptop Journal: type, tap a day, dismiss dialog | Confirm; stay on page | Dialog "You have unsaved text. OK opens that day and discards what you typed. Cancel stays here..."; Cancel keeps page and text; OK opens the day; no dialog when box empty | PASS |
| 23 | Learn: click an answer | Card finishes with a word result | Card becomes done at once, text "Correct. ..." or "Not quite. ...", next card unlocks, day line +1 | PASS |
| 24 | Learn: keys 1-4 | Picks that option on the focused card | 2 and 3 pick options; 4 on a 3-option card does nothing; digits ignored after answering | PASS |
| 25 | Learn: Helped / Meh | Pressed state | aria-pressed true on the chosen one only | PASS |
| 26 | Learn: finish the day, Load more | Finished text, button | "You have finished today's cards." Load more becomes the main button; after press: note "Showing 10 more cards", progress 10/20, new locked cards | PASS |
| 27 | Laptop Learn: option, Helped, key 2, Snap/Flow | Same behaviour | Works; day line shows 10/20 and 12/20 (phone answers arrived); Snap and Flow switch views | PASS |
| 28 | Week bars | Words with each bar | 3 progress bars with "0.0 of 28.6 h / behind by 28.6 h" etc. | PASS |
| 29 | Week Details fold open/close | Toggles | Closed at start, opens, closes, opens | PASS |
| 30 | Week fold across a redraw | Stays open | Stayed open after a rating tap (redraw), after 22 s, and after leaving and returning | PASS |
| 31 | Week fold across a sync-driven redraw | Stays open | Watched #main for 5 minutes: it was rebuilt 4 more times when the laptop's answers arrived (chip back to "Synced"); fold stayed open every time | PASS |
| 32 | Status folds (Recent actions, System check, Phone log) | Stay open | All three stayed open after Sync now and after 20 s | PASS |
| 33 | My model: totals out of range | Red message | Phone and laptop: 10/10/10 gives "Total now: 30 (allowed 6 to 14): outside the allowed range" in red rgb(168,56,42); phone Save with 11 gives "Each number must be 0 to 10." | PASS |
| 34 | My model: fix the numbers | Message clears | Total line is fine again, but "Each number must be 0 to 10." stays | FAIL (defect 5) |
| 35 | My model: Reset | Two-tap confirm that survives a redraw | First tap shows "This forgets which sources and areas helped you. Sure?" with Yes / Cancel; still shown after a redraw (theme tap) and after 20 s; Cancel restores | PASS |
| 36 | Review queue | Empty or item states | Empty sentence on phone and laptop; item states not testable (no items) | PASS |
| 37 | Privacy tables | One per day | Phone and laptop: two tables (17 and 16 rows), no overflow (phone tables scroll inside a box) | PASS |
| 38 | Laptop Setup progress bar | n of 6 per step | Progress 1/6 to 6/6 with labels "Step n of 6" | PASS |
| 39 | Laptop sticky Save bar | Stays inside the viewport | 1400x850: 781-850 (flush), at page end 712-781; 800x900: 831-900; 390x844: 719-788 and 634-703 at end; never leaves the viewport | PASS |
| 40 | View transition on page change | No console errors | Phone: wrapped startViewTransition, 5 route changes by real taps gave 5 transition calls, 0 console errors. Laptop: the cross-document @view-transition rule is in app.css and 3 sidebar clicks gave 0 errors, but I could not prove the fade ran | PASS (laptop fade unproven) |
| 41 | Journal counter near and over the limit | Calm colour change | Laptop: red "count over" at 1100 words. Phone: no change at 950 or 1100 (same grey, same class); error only after pressing Save | FAIL (defect 4) |
| 42 | Phone About step text | "Step n of 6" | Always "Step 1 of 6." even on steps 3 and 4 | FAIL (defect 2) |
| 43 | Offline page theme button | Present | No #theme-btn on offline.html (theme itself is honoured) | FAIL (defect 6) |
| 44 | Laptop More dropdown, Esc | Closes | Stays open on Esc (closes on outside click); phone menu closes on Esc | FAIL (defect 7) |

## 3. Defects and gaps

No BLOCKER found. All pages load, nothing overflows at phone width, no console errors in normal use.

1. SHOULD, phone 390, first run: the theme button is not reachable. It exists but sits in the hidden tab bar, so the
   plan item "theme button on the first-run form" is not met (a person who needs dark mode cannot set it before
   typing the token).
2. SHOULD, phone #/about: the text reads "Step 1 of 6." on every step. There is also no progress bar and "Save this
   step" is not pinned to the bottom (it scrolls with the form). The laptop wizard has all three.
3. SHOULD, laptop /setup?step=1 at 800 to 1000 px wide: the page scrolls sideways (827 px at 800, 1031 at 1000,
   837 with Larger text; fine from 1100). Cause: the area rows (".row2": name box and "Remove") need 791 px inside a
   728 px column. No other page overflows at any size tested.
4. SHOULD, phone #/journal: the counter never changes near or over the limit (950 and 1100 words look like 0
   words); the "Too long" message shows only after Save. The laptop counter turns red and says over.
5. SHOULD, phone #/model: the red "Each number must be 0 to 10." stays after the numbers are corrected. Also 6/6/1
   (only 1 for "Outside your areas", rule says at least 2) shows a normal total; the rule is only named in the hint.
6. NICE, /static/offline.html: no theme button (page follows the stored theme, and the Tab stop and dark colours work).
7. NICE, laptop More dropdown: Esc does not close it (both widths); outside click does.
8. NICE, phone Journal: typing a draft marks the day "has an entry" in the strip (dot count 5 to 6) before anything
   is saved. Pressing "Save and analyse" with an empty box gives no message at all.
9. NICE, phone top bar and sub-screens: top bar has only the sync chip (no screen title, theme button is in the
    bottom bar); Review, Privacy and My model have no back link (plan section 5 and 6 mention title and back arrows).
    Week rating is bare 1 to 5 buttons without end words ("not good" to "very good").
10. NICE, phone chip: "N waiting to send" also counts commands already in the cloud that the laptop has not read yet
    (laptop reads every 4 minutes); it reached 16. Plan wording was "Waiting for laptop (n)".
11. NICE, phone keyboard use: the first Tab stops are the sync chip, Do, Learn (then Journal, More and the theme
    button, by page order) before any page content; no "Skip to content" link (the laptop has one).
12. NICE, first-run error "The token was not accepted." does not say what to do next (check the token in Cloudflare).
13. NICE (robustness, found through the bench): after the cloud lost its data, the laptop did not resend snapshots
    and kept a cursor ahead of the cloud's, so phone taps were never read until I reset two bench rows. A real
    Cloudflare store should not lose data, but one line in Status ("laptop and cloud out of step") would help.
14. NICE, size: app.css is 33,167 bytes (8.5 KB gzipped); plan budget says under 30 KB. Fonts are 17 KB each (two).
15. Minor note: reloading the phone while a sync is running logs "net::ERR_ABORTED" for /v1/push once. Harmless.

## 4. Not testable here

- A real phone: touch feel, swipe between Learn slides, on-screen keyboard overlap with the Journal box and bottom
  bar, safe-area padding on a notch phone, vibration on Done, install-to-home-screen as a PWA.
- Tailscale and Syncthing paths (Status shows "? Tailscale ... command was not found"), and the Cloudflare cloud
  itself (only the local dev server was used).
- Offline use and the service-worker update flow (no real offline test; the offline page was only opened directly).
- Real screen reader behaviour (only labels, roles and live regions were read from the page).
- Review queue item states (the bench has no uncertain episodes), the Learn "Loading the rest" line, the Do
  "gap" warning state, Journal save and analyse (needs the real model; bench uses a stub).
- Screenshots were saved in the scratchpad but not looked at (the owner asks before images are viewed); all
  findings above come from measured values and page text.
- Contrast ratios were not re-measured; only computed colours of body and the Dark/Light values were read.

## 5. After the walkthrough: Opus review and fixes (final build, phone v38)

Fixed after the walkthrough: the phone first-run screen keeps a theme button (top left); the laptop Setup step 1 no longer scrolls sideways at 800 to 1000 px (a checkbox was stretched to 100% by the area-row rule); the phone Journal counter turns red and says "too long" over the limit; My model shows every rule live (each number, the total, the minimum for "Outside your areas") and clears an old error when a number changes; Esc closes the laptop More menu; the token-refused message says where to press Set up again.

Fixed after the Opus review (no blocker found; the sync, outbox, Do and CSP files are byte-identical to the v15 zip): the Learn locked-card note keeps full contrast; static files on the laptop are always revalidated, so new pages never meet an old stylesheet; the phone's key handler is bound to the page container that stays (it was bound to an off-screen div, so arrows and Q did nothing on the phone) and keys 1 to 4 answer only the card you are on; the screen fade can no longer overwrite a newer render; "Set up again" asks first; the chip is hidden while the banner shows the same message; Appearance is reachable from the More menu on both devices; the More items stay open in the left rail even in browsers without `::details-content`; the Appearance block no longer leaks listeners; the icons are precached; the offline page has an icon link.

Corrections to section 2/3 above: the laptop has NO cross-document `@view-transition` rule (the fade exists on the phone only); the first-run bug found during the final check (a comment swallowed a declaration in the screen-swap code, blanking every phone page) is fixed and guarded by a test and by `scripts/ui_smoke.mjs`.

## 6. Learn as a full-screen snap feed (added after the walkthrough, owner request)

The Learn tab on phone-size screens is now a vertical snap feed: every card is exactly one screen tall (between the pinned day line and the tab bar), one swipe moves exactly one card, horizontal swipes move between the parts of a card, and long content scrolls inside the card. Checked in a real browser with touch events at 390x844: 10 gesture types (slow, medium, short, fast, 1400 px flicks, up and down, from the cover) each ended on exactly one neighbouring card with no bounce; the same card stayed in place across a page redraw; the Helped/Meh/No buttons stay reachable at the largest text; cards fit without inner scrolling at all text sizes on 390x844 and up to Large on 360x740. Web research found that `scroll-snap-stop: always` is documented to stop fast flicks, but in practice it did not (the browser flew over cards), and smooth scrolling on the scroller is known to defeat it; so smooth scroll is off in this view and a small guard in `feed.js` (`bindSwipeGuard`) holds a swipe between the neighbouring stops. Known limits: tested in Chromium only (Safari has known snap bugs, see the research notes in the session); an intermittent snap-back from the cover position was seen once in about 25 trials and could not be reproduced.

