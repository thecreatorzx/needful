# Needful UI/UX remodel: approved plan

Status (2026-12-17, final): the remodel is BUILT and was tested here with dummy data on both apps (phone shell v38, laptop service worker v5). The owner approved the font download and hiding the tab bar on first run, and asked for the zip to be repacked.

Built: Learn as a full-screen snap feed on phone-size screens (every card one screen tall, one swipe = one card, the day line pinned, the same card shape will hold photos or video later); the new palette and a neutral charcoal dark theme; the Auto/Light/Dark switch (also on the first-run screen); the sync chip; the extended More menu (Review queue, Privacy ledger, My model, Appearance); the day lines on Do and Learn; the 14-day strips on Journal and Timeline; the reshaped Status page with folds; Week bars with the table under Details; Review, Privacy and My model polish; the first-run form with Show/Hide and no tab bar; the laptop left sidebar from 1000 px; text size, vibration on Done and the Appearance page; the screen fade; the Atkinson Hyperlegible font (self-hosted, SIL Open Font License); the new icon; quiz keys 1 to 4 (only on the card you are on); the finished-today line; the sticky Setup save bar.

Deliberately NOT built (recorded so nobody thinks they exist): tab icons and an icon sprite (tabs stay text); a Review count badge; phone toasts outside the page area; My model steppers (plain number boxes with a live total instead); a lock glyph on locked Learn cards; Timeline as a vertical list (it stays a table); Do as rows (it stays cards); end words on the Week rating; a Setup stepper and pinned Save on the phone (the laptop wizard has both); a theme button and a skip link on the offline page and the phone. The copy table in section 8 was applied only partly (one Status heading on both devices, clearer messages); button labels such as Done, Not relevant, Meh and Save and extract were kept because tests, the checklist and the owner's habits use them. app.css is about 33 KB against the 30 KB budget.

Checks: `scripts/ui_smoke.mjs` visits every phone and laptop screen in a real browser and fails on any script error, console error or failed request (clean on the final build); the independent walkthrough is `docs/ux-walkthrough.md`; an Opus review found no blocker and its findings were fixed (see the end of the walkthrough). Not testable here: a real phone, real Tailscale/Syncthing, Safari and Firefox (Chromium only), the update of an installed phone app from v15, offline mode on a real device.

Goal: an app the owner opens every day: calm, easy on the eyes, friendly to a normal user, on phone and laptop, with a fixed Auto/Light/Dark switch on every page. The feeling is a well-kept notebook, not a dashboard or a game: quiet, steady, kind. No streak pressure, nothing flashing.

## 1. What is approved and frozen

A look-and-usability remodel with NO change to what the app does.

Frozen (never touched by the remodel):
- Every command name and argument, every snapshot key and record id, the outbox rules, sync, laptop logic, database tables.
- The Do rules, the Learn queue, ranking and recall logic, and what every button DOES.
- Hash routes and logged page names (section 7).

Allowed: markup, CSS, view code that only draws things, UI-only state kept in the browser (theme, later text size), small UI components, button and label text, new static files (theme.js, icon sprite, later a font).

Design rules that apply everywhere:
- Type in P0 to P5 is the system font stack: 17 px body, line height 1.55, at most 66 characters per line. No download.
- Two radii (12 px surfaces and buttons, 999 px chips). One shadow, only on floating parts (tab bar, sheets, toasts). Space and hairlines instead of identical boxed cards.
- One memorable element, the "day line" under the title on Do and Learn: a thin line that fills as today's items are finished. It carries real information (Do: actions done of planned; Learn: cards finished of today's batch).
- Motion only answers a tap: pressed state, option select, card advance, a 160 ms screen cross-fade (P6). All of it off under `prefers-reduced-motion`.
- Touch targets 48 px (never under 44 px), 8 px apart. Bottom bar at most 5 items (we use 4).
- State is never shown by colour alone: a word or glyph always comes with it.
- Performance budget: CSS under 30 KB, no new libraries, no network calls added.

## 2. Phases

Order is fixed. Every phase ends on disk with its gate (section 9).

| Phase | Contains |
|---|---|
| P-pre | Baseline: restart the bench (`node cloud/devserver.mjs 8799`, `scripts/dev_bench.py` with the scratchpad home) and screenshot every current screen: phone 390 light and dark, laptop 1280. Do, Learn, Journal, Timeline, Week, Status, Setup/About, Review, Privacy, My model, first-run form, offline page, away banner, Finish-setup banner. These are the "before" images. |
| P0 Foundations (phone v16) | Token VALUES for light and dark (names unchanged), contrast table, `theme.js` and the Auto/Light/Dark button, both `theme-color` metas and one neutral manifest colour, base component polish (button, chip, row, toast, empty and error states), the copy table (section 8), an inline `<symbol>` icon sprite. This alone fixes the blue-dark complaint. |
| P1 Shell (phone v17) | Phone top bar (theme button moves here), phone sync chip, 48 px bottom tab bar, the existing More menu extended, back arrows on sub-screens, `review`, `privacy`, `model` added to `PAGES`. Laptop top tabs polished, Review, Privacy and My model added to the laptop More dropdown. |
| P2 | Do and Journal. |
| P3 | Learn (the largest, most used screen). |
| P4 | Week, Timeline, Status and help, Setup/About, Review, Privacy, My model, first-run form, offline page, and every empty and error state. |
| P5 Polish and audit | `web-design-guidelines` review of every edited file, keyboard walk of Do, Learn, Journal, zoom to 200 percent, one Opus review of the built result (about 600 words: coupling risks and missing screens), fixes. |
| P6 (right after P5 unless the owner cancels it) | Self-hosted font (Atkinson Hyperlegible woff2, `font-display: swap`; the download needs the owner's explicit yes, with file, source and size stated first) and a text-size setting (100, 112, 125 percent); View Transitions for screen changes (only started from the hashchange handler around `main.replaceChildren`, errors caught, off under reduced motion); laptop left sidebar (a sidebar above about 900 px, the same markup becoming the bottom bar below that, one CSS layout); new app icon; Week bars (dataviz skill; the table stays under Details); Setup stepper; haptics; extra keyboard shortcuts. |

P6 is part of the goal, only ordered last because it costs the most AI budget for the least daily benefit.

Skills per phase: `frontend-design` for P0 tokens (including its generic-defaults check); `web-design-guidelines` at the end of every phase; `dataviz` for the P6 Week bars.

Versions: phone v16 (P0), v17 (P1), then one bump per phase that adds or changes a phone file. Never "v16a".

**Packing rule.** All build work stays on disk. `~/Desktop/needful.zip` is NOT repacked until the owner confirms the v15 zip is already on the laptop and its logs are read; logic bugs found in those logs are fixed BEFORE any UI work is packed, so logic results and UI changes never mix. After that: one repack after P5 (or at a midpoint the owner chooses) and one after P6. The owner judges the look from the real P0 build on their own phone (a one-zip update, cheap to revert); a separate mock page is made only if they ask.

## 3. Design tokens

Token NAMES stay exactly as in `cloud/app/app.css` (the colour-match test in `cloud/test_shell.mjs` reads them). The remodel changed VALUES only. Dark has no blue: it is warm charcoal with off-white text. The values below are the ones now in `cloud/app/app.css`.

| Token | Light | Dark | Use |
|---|---|---|---|
| `--bg` | #f3f4f1 | #1a1b1a | page |
| `--surface` | #fbfbfa | #232422 | cards, sheets, inputs |
| `--fg` | #1f2421 | #e7e6e1 | text |
| `--muted` | #5a635e | #a6aaa4 | secondary text |
| `--line` | #d9dbd6 | #3a3c37 | dividers only (decorative) |
| `--control` | #7a837d | #80857e | input and button borders |
| `--soft` | #eceee9 | #2b2d2a | quiet fills, pressed state |
| `--accent` | #1f6f66 | #72c2b4 | primary action, active tab, day line |
| `--accent-soft` | #dcece9 | #1f3a36 | selected and active fills |
| `--on-accent` | #ffffff | #0f1f1c | text on accent |
| `--focus` | #1f6f66 | #72c2b4 | focus ring (same as accent) |
| `--ok` / `--ok-bg` | #1d6b3f / #e2f1e7 | #7ccb9b / #1e3326 | success words |
| `--bad` / `--bad-bg` | #a8382a / #fae8e4 | #f09a8b / #3c2420 | problem words |
| `--warn` / `--warn-bg` | #7e5210 / #faebd0 | #e7b565 / #3a2f1a | "needs you" cues (Do gap, Review) |
| `--slot-gap` | #7e5210 | #e7b565 | Learn slot: your gap (amber) |
| `--slot-own` | #1f6f66 | #72c2b4 | Learn slot: your areas (teal) |
| `--slot-out` | #5f51a3 | #b7a8f0 | Learn slot: outside your areas (lilac) |

Slot colours keep their meaning but are drawn as a small dot plus a word, never a coloured box.

Contrast (WCAG ratios, computed from the values above):

| Pair | Light | Dark | Need |
|---|---|---|---|
| `--fg` on `--bg` | 14.27 | 13.82 | 4.5 |
| `--muted` on `--bg` (light) / on `--surface` (dark) | 5.63 | 6.61 | 4.5 |
| `--accent` on `--bg` (light) / on `--surface` (dark) | 5.40 | 7.49 | 4.5 |
| `--on-accent` on `--accent` | 5.96 | 8.18 | 4.5 |
| `--control` on `--surface` | 3.78 | 4.14 | 3.0 (UI borders) |
| `--warn` on `--warn-bg` | 5.76 | not listed, checked in the P0 gate | 4.5 |

Dividers (`--line`) are decorative, about 1.35 to 1 in light and 1.40 to 1 in dark; they never carry meaning and are never used as an input border. Amber text uses `--warn` (#7e5210), not a lighter amber, because the first draft's amber failed AA at about 3.1. Every other token pair used as text on a background is checked in the P0 gate and any failure is fixed before P0 is called done.

CSS shape: `:root` holds light; `:root[data-theme=dark]` holds dark; `@media (prefers-color-scheme: dark)` holds dark again for `:root:not([data-theme=light])` (CSS cannot share a block between a media query and an attribute, so the dark values are listed twice on purpose; `tests/test_phone_assets.py` checks the copies carry the same values).

## 4. Theme switch

- One fixed round icon button, `#theme-btn`, on every page on phone and laptop. It cycles Auto, Light, Dark. Auto (the default) follows the device.
- The choice is stored in `localStorage` under `needful.theme`, per device (phone and laptop are separate). Auto removes the key.
- `theme.js` is an external classic script in `<head>` (so the theme is set before the first paint, no flash). It sets `data-theme` (light or dark; removed for Auto) and `data-mode` (auto, light, dark) on `<html>`, sets `color-scheme` through the CSS, and rewrites BOTH `theme-color` metas (a manual choice overrides both; Auto restores the two media-query metas and follows the system by itself). It also updates the button's label, for example "Theme: auto, follows your device. Tap for light."
- The web manifest cannot hold per-theme colours: one neutral `background_color` and `theme_color` (#f3f4f1) replaces the old blue.
- Placement in P0: the existing tab or header row (phone `cloud/app/index.html`, laptop `base.html`), on `offline.html`, and on the phone first-run token form. In P1 the phone button moves into the new top bar; the laptop button stays in its header row (P6 moves it to the sidebar).
- Appearance in the More menu also offers the theme (text size joins it in P6).
- The same `theme.js` file is used on phone and laptop (byte-identical copies).
- Wiring: phone `sw.js` SHELL lists `/theme.js`; the laptop `static/sw.js` caches `/static/theme.js` and bumps its `V` when files change; `offline.html` loads it.

## 5. Navigation

**Phone.** A short top bar (screen title, sync chip, theme button) and a bottom tab bar with four tabs: Do, Learn, Journal, More. Tabs are 48 px high, with an inline-SVG icon and a label, safe-area aware. The first tab is named Do (Do and Learn are two equal parts of the product). The bar is on every screen; sub-screens get a back arrow in the top bar. The tab labels may change; routes and logged page names may not. The last tab is NOT remembered (it fights `start_url` `#/do` and skews the logged page counts).

**More menu.** The phone already has a More menu (a `<details>` in `index.html` with Week, Timeline, Status, Setup and About me). It is extended, not invented, to: Week, Timeline, Review queue (count badge when items wait), Privacy ledger, My model, Setup and About me, Appearance, Status and help.

**Laptop.** Keep and polish the top tabs: Do, Learn, Journal, More (dropdown: Week, Timeline, Status and help, Setup and About me, plus Review queue, Privacy ledger, My model). The left sidebar is P6.

**Phone-only sync chip.** Three states: "Synced", "Waiting for laptop (n)", "Offline". It is fed from `runSync` results (not a new laptop feature), has no "Syncing" flash on the 15-second rounds, and replaces the overlapping text of the existing banner (`#banner`) instead of adding a second element. Space is reserved so nothing jumps. Tapping it opens Status and help.

## 6. Screen by screen

Each entry: what changes visually, then what must stay.

1. **Do.** Rows, not boxed cards: time and anchor, a sentence "25 min, task", the why line, then "Mark done" (primary) and two quiet buttons "Not now" and "Not for me". The day line under the title. Finished state: "That's today done. Nothing else is needed." Finish-setup, not-enough-data and low-mood states get warmer copy and ONE clear next step; the journal-gap card becomes a compact row of "Write 15/12" buttons for the missing days. Stay: the three answers send the same `do.feedback` with `done`, `not_now`, `not_relevant`; the local answer is stored first, then queued; no Undo (it would delay queuing and change outbox timing); Do rules and the 4-of-7 journal rule.
2. **Learn.** Reads like a page: slot dot and word, title, source and date, body at a comfortable measure, parts as slides with dots, quiz options as large full-width rows with a clear right or wrong (words and icon), the AI-digest badge as a small chip, three equal rating buttons, day line and "6 of 10". Recall stays at the top, quieter. The phone always shows Flow; there is no Snap/Flow switch on the phone (the laptop keeps its Snap/Flow buttons, default Flow). Stay: queue, ranking, recall, the part position restored after a redraw, the offline reveal and the random-card fallback with their messages.
3. **Journal.** One writing surface: large text area, live counter against the word and character limits (calm colour change near the limit), a 14-day strip (dots only for days the phone actually holds, today marked) PLUS the existing "Other day" date field so older dates stay reachable, one status line, the breakdown below as a simple list. Stay: draft safety, one press is one request, repeated saves merged, past-day entry, `journal.submit`. No autofocus on the phone (a focused text box pauses redraws, which would freeze the status line); the laptop may focus.
4. **Week.** A summary in words first, the table kept (P6 adds bars with the table under Details), a five-dot rating with words at the ends ("not good" to "very good"), the "Where the time went" block, "What this time means" (own words), "Recurring frustrations", "Commitments". The "Which area was this?" list stays on Week (it uses the week snapshot and `wassign`, not the review snapshot). Stay: every number, the rating and assign commands.
5. **Timeline.** The same 14-day strip beside the existing day picker, a vertical time list, tracker versus journal shown by a word, not colour. Stay: only the days the phone holds; the "Without a clock time" list.
6. **Status and help.** The first line is one sentence ("Everything works", or the first problem in plain words with its fix) and the Sync now button. Connections as a list (OK, CHECK, PROBLEM, each with words). Recent actions, System check, Phone log and Set up again sit under a collapsed Details (open or closed state kept per route). Stay: connection logic, Check system, Copy log, Clear log, Set up again.
7. **Setup and About me.** 48 px inputs, a sticky save bar, the class choice as clear radio rows with their meanings, step text "Step 2 of 6". The stepper with dots is P6. Stay: saves send the same profile commands as one batch; the "waiting for the laptop" lock on step 1; the laptop's full-page form posts.
8. **Review.** One episode per block with its three actions as large buttons (Confirm area, Choose another area, Not right), a count badge in More. Stay: the review snapshot and commands; "only confirmed episodes count".
9. **Privacy.** The "what never leaves" sentence first, then a short table per day with sizes. Stay: counts, kinds, host names and sizes only.
10. **My model.** Three steppers (minus, number, plus) with a live total and the rule in words, learned preferences as a short ranked list, reset behind a confirm sheet. Stay: limits (each 0 to max, total range, minimum for outside areas), the reset command. The confirm sheet's open state is kept per route.
11. **First-run token form.** One screen: owner token and passphrase fields with show and hide, the optional laptop address, one button, errors that say what to do. The theme button is present. The tab bar is hidden until setup is done (it leads nowhere before that); Do's "Finish setup" card remains the guide afterwards.
12. **Offline page** (`offline.html`). One friendly screen, loads `theme.js`, says what still works and what to do.
13. **Laptop demo banner** ("Demo mode: made-up data, not yours.") and the Finish-setup banner: one calm banner style, same tokens, not alarming. Stay: they show exactly when they do today.
14. **Learn locked cards and "Loading the rest".** A locked card keeps its note ("Answer the question above, or skip it, to open this one.") and gets a lock glyph; it is skipped by arrow-key navigation as today; "Loading the rest of today's cards..." keeps its space so the page does not jump.
15. **Week meaning, frustrations, commitments.** Plain headings and short lists using the same row style; empty sections say what will appear.
16. **Status Recent actions table and log pill.** The table becomes a short list (what, state, when) with words for states; the "jump to newest" pill keeps its behaviour, 48 px target, label kept.
17. **Journal "Not accepted" and too-long errors.** Shown in the status line with `role="alert"` or `role="status"`, in `--bad` plus words, always saying what happened and what to do (section 8).
18. **Tab bar during first-run setup.** See entry 11.
19. **Global states.** Loading: a quiet line, no skeleton (a 300 ms skeleton only adds delay). Empty: one sentence that says what will appear and when, plus an action when one exists. Error: what happened, what to do, a retry. Offline and waiting: the sync chip. Toasts (phone): "Saved", "Sent to the laptop", with `aria-live`, living OUTSIDE `#main` so a redraw never removes them. On the laptop, forms stay full-page posts and the same words appear in the page's own result line (no fetch conversion: that would change behaviour).

## 7. Frozen couplings

1. **Phone CSP** (`cloud/app/_headers`: `default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:`). No inline `<script>`, `<style>` or `style=""` on the phone. The theme code is the external `theme.js`. Inline SVG is fine. JS setting `el.style.x` is fine. The laptop sets no CSP but uses the same external file so there is one code path.
2. **Hash routes and logged names.** Routes `#/do`, `#/learn`, `#/journal?date=`, `#/week`, `#/timeline`, `#/status`, `#/about`, `#/review`, `#/privacy`, `#/model` and the logged page names (`phone.page` from the `PAGES` set in `cloud/app/app.js`, `app.page name=` from `PAGE_NAMES` in `api/main.py`) are not renamed. `scripts/claude_report.py` counts them and the owner will choose bar items from those counts. Add `review`, `privacy`, `model` to the phone `PAGES` set (an addition, nothing renamed).
3. **Byte-identical copies:** `app.css` (cloud and `src/needful/api/web/static`), `feed.js` (cloud `lib/` and static), `theme.js` (cloud and static). `tests/test_phone_assets.py` checks them; check with `cmp` after every edit.
4. **Tests that depend on markup**, updated in the same step, assertions never loosened: `cloud/test_shell.mjs` (every `href="/..."` must exist, so no external `/icons.svg#x`: use an inline `<symbol>` sprite; bans inline `style=`; its colour-match test must still see the token names), `cloud/test_app.mjs` (its fake DOM has no `createElementNS` or `classList.remove`: extend it when `feed.js` changes), `cloud/test_more.mjs`, `cloud/test_phone_queue.mjs`, `tests/test_status.py` (`serviceWorker.register('/sw.js')` stays in the HTML of `/`; nav labels and `data-tab` order), `tests/test_m2b_ui.py` (`id="live"` and exactly two `class="job"` in `status.html`).
5. **Wiring of every new static file:** phone `sw.js` SHELL precache, with `V` in `sw.js` and `SHELL` in `version.js` bumped together (a test checks they match; the SW falls back to `index.html` for any uncached file, so a missing entry breaks silently); `cloud/devserver.mjs` `TYPES` map (add `.woff2` and `.svg` when used); laptop `static/` and its own `static/sw.js` (cache list and `V`); `scripts/pack.py` includes everything not excluded.
6. **UI-only state survives redraws.** `render()` rebuilds `#main` on every press and every sync. Open or closed state of Details, the My model confirm sheet and Learn trust sections is kept in a module-level map keyed by route and re-applied after each draw. Toasts and the sync chip live outside `#main`. The Learn part position is already restored and stays so.
7. **No autofocus on the phone Journal** (the draw-skip while a text box has focus would freeze the status line).
8. **Theme button id and `data-mode`/`data-theme` attributes** are read by `theme.js` and CSS; keep `#theme-btn`.

## 8. Copy table

Rules: plain sentence case, active verbs, one name per action everywhere, errors say what happened and what to do, empty states say what will appear and when. Only button and label TEXT changes here; commands, routes, snapshot keys and stored answer values (`done`, `not_now`, `not_relevant`, `helped`, `meh`, `no`) stay.

| Action or place | Today | Use everywhere |
|---|---|---|
| Finish an item (Do, Learn) | "Done" (Do), "Mark done" (Learn) | Mark done |
| Postpone (Do, Learn) | "Not now" (Do), "Skip" (Learn) | Not now |
| Reject an item | "Not relevant" | Not for me |
| Learn rating | "Helped", "Meh", "No" | Helped, So-so, Not useful |
| Learn skipped hint | "Skipped" | Not now |
| Learn locked card note | "Answer the question above, or skip it, to open this one." | Answer the question above, or choose Not now, to open this one. |
| Load more | "Load more cards" (phone), "Load more" (laptop) | Load more cards |
| Save a journal | "Save and analyse" (phone), "Save and extract" (laptop) | Save and analyse |
| Save over a day that has an entry | "Replace and re-analyse" | Replace and analyse again |
| Journal busy | "Saved, waiting for the laptop" | Saved. Waiting for the laptop |
| Retry | "Try again" | Try again |
| Clear a text box (laptop) | "Clear" | Clear text |
| Review confirm | "Confirm {area}" | Confirm {area} |
| Review reject | "Reject" | Not right |
| Review other area | area name buttons | Choose {area} |
| My model save | "Save" | Save card mix |
| My model reset | "Reset learned preferences" | Reset learned preferences |
| Reset confirm | "Yes, forget everything learned", "Cancel" | Forget what it learned, Keep it |
| Setup next step | "Save this step" (phone), "Save and continue" (laptop) | Save and continue |
| Setup last step | "Save and finish" | Save and finish |
| Setup from About | "Save", "Cancel" | Save changes, Cancel |
| Setup skip | "Skip" | Skip this step |
| Open setup | "Open Setup" (phone), "Continue setup" (laptop), "Add it" | Continue setup |
| First-run submit | "Set up" | Connect this phone |
| Sync (phone) | "Sync now" | Sync now |
| Sync (laptop) | "Sync phone data now" | Sync phone data now |
| System check | "Check system" | Check system |
| Log buttons | "Copy log", "Clear log" | Copy log, Clear log |
| Start over | "Set up again" | Set up again |
| Status page and tab | "Status", "System status" | Status and help |
| Timeline and Week pickers | "Show" | Show day, Show week |
| Back link | "Back", "Back to Week" | Back |

Messages (the wording to use; the condition that triggers each stays as today):

| Where | Use |
|---|---|
| Do, finished | That's today done. Nothing else is needed. |
| Do, no targets | Add a weekly target and a routine time on the laptop. Then Do can suggest actions. |
| Do, not enough journals | You have 2 of the last 7 days written. Do needs 4. Write the missing days below. |
| Do, low mood | Take it easy today. Nothing is needed. If the last days were heavy, talk to someone you trust. |
| Do, no free moment | No free moment in your routine today. Quiet hours cover all your anchors. |
| Waiting for laptop (any screen) | Waiting for the laptop's first update. Open Needful on the laptop with the cloud switched on. |
| Learn, empty | No cards are ready yet. New cards appear after the laptop next syncs. |
| Learn, loading | Loading the rest of today's cards... |
| Learn, end of batch | You've finished today's cards. Load more cards if you want to keep going. |
| Learn, nothing new | No new items in your library yet. The routine adds more a few times a day. |
| Learn, offline | No more cards right now. Try again when you are online. |
| Journal, not accepted | The laptop did not accept this entry (code). Edit it and save again. |
| Journal, too long | Too long: 1100 words (limit 1000). Shorten it and save again. |
| Journal, saved | Saved on this phone. It will go to the laptop when there is a connection. |
| Review, empty | Nothing to review. Episodes the analysis is unsure about will appear here. |
| Privacy, empty | Nothing was sent or fetched in this time. |
| Sync chip | Synced, Waiting for laptop (3), Offline |
| Offline banner | Offline: this phone has no internet. Showing what it has. 3 actions will send when you are back online. |
| Token refused | The cloud refused the token. Open More, Status and help, and choose Set up again. |
| Cloud unreachable | The cloud could not be reached (reason). Nothing is lost. The app tries again soon. |
| First-run errors | That passphrase does not match the one on the laptop. Check it and try again. / The cloud did not accept the token. Check it in Cloudflare and try again. / No connection. Try again when you are online. / Too many requests. Wait a minute and try again. |
| My model errors | Use whole numbers. / Each number must be 0 to N. / Together they must add up to A to B (now T). / Outside your areas needs at least N. |
| Setup sent | Saved. The laptop applies it within about 4 minutes, then this screen updates. If the laptop changed this step meanwhile it refuses, and Status and help shows why. |

## 9. Verification gate

Every phase, before it is called done:
- `uv run pytest -q` passes; `cd cloud && node --test test_*.mjs libcontract.mjs` passes.
- `cmp` of the two `app.css`, the two `feed.js` and the two `theme.js` copies: identical.
- `node --input-type=module --check < file` for every edited JS file.
- Phone `V` in `sw.js` equals `SHELL` in `version.js`; every new phone file is in SHELL; laptop `static/sw.js` updated when its files changed.
- A real-browser load of the phone app and the laptop pages on the bench (set up through the UI as in the e2e run), no console errors, no CSP errors.
- Screenshots of the CHANGED screens at 390 px and 1280 px, light and dark, compared with the P-pre baseline.
- `web-design-guidelines` review of the edited files; findings fixed or recorded.
- `claude_report.py` still reads its evidence rows (page names unchanged).

Additional per phase:
- **P0:** contrast table recomputed from `app.css` and matching section 3; theme button cycles Auto, Light, Dark with no flash on reload; both `theme-color` metas change; `frontend-design` generic-defaults check done; the owner looks at it on their own phone.
- **P1:** all four tabs and every More item reach their route; Review, Privacy, My model counted in the page log; chip shows the three states from real `runSync` results; no second banner appears.
- **P2:** Do answers still queue the same commands (read the outbox); Journal save, busy, retry and too-long paths all show their lines; no autofocus on the phone.
- **P3:** Learn queue, recall, quiz, rating, Load more and the offline reveal behave as before; part position survives a sync redraw; keyboard arrows and `q` still work.
- **P4:** every screen in section 6 loaded in both themes; Details, confirm sheet and trust sections keep their state across a redraw; offline page and first-run form render with the theme button.
- **P5:** keyboard-only walk of Do, Learn, Journal; zoom to 200 percent without sideways scroll; touch targets 48 px with 8 px gaps; Opus review (about 600 words) answered.
- **P6:** font file size and source stated and approved before download; View Transitions start only from the hashchange handler and fall back to a plain swap; everything off under reduced motion; Week bars have a text alternative and the table remains.

Budget note: Claude usage is the real limit. Work in phase-sized sessions, use agents only on separate files, start nothing above 90 percent usage.
