# Redesign 2, round 2: owner's review after real-phone testing (2026-12-18)

Result of the scroll test: variant B (own paging) perfect, A skipped a card on a hard flick, C (old build) showed the old jitter. The shipped Learn pager is built on B.

Owner rule above all: the theme and the look are loved. Change nothing drastically; only what is listed.

1. **Tab switching delay.** Switching Do/Learn/Journal/More shows a small delay. Find the cause (render builds off-screen, awaits IndexedDB reads, View Transition fade, redraw gating). Goal: 5 to 10 switches in 5 seconds feel instant (paint the last known page at once, refresh in the background; no fade on tab switches; cache the built page per route).
2. **Remove "Load more cards".** Past the last card, loading starts by itself with a loading card, then new cards appear (the usual endless-feed behaviour). Keep the finished-today line and the offline/empty messages.
3. **Week page.** "How did this week go?" (ratings) and "Which area was this?" (assigning) take too much room and the option selectors look poor. Research better patterns (compact rating row with labelled 1-5 segmented control, an assign sheet / chips) and apply.
4. **Text sizes.** Add Small and Very small to Normal, Large, Larger (so: Very small, Small, Normal, Large, Very large). Every size needs its own alignment check on every page (a size matrix in `ui_audit`: no sideways overflow, no clipped text, buttons such as Helped/Meh/No must not wrap badly). Learn "Helped" already wraps at large sizes.
5. **Appearance.** It exists twice (Status and its own page): keep one (the own page), Status links to it. Vibration: stronger and editable (strength levels Off, Light, Medium, Strong, with a pattern, not one short tick), feel test notes. Add more controls after research (examples: accent colour choice among a few, reduce motion, compact/comfortable density, line spacing, left/right-handed bottom bar, default start tab, haptics per action, show/hide the sync chip). Do not change the theme itself.
6. **"i" help button on every page** (Do, Journal, Week, Timeline, Review, Privacy, Status, Setup, My model, Appearance) opening a sheet like the Learn card sheet that says in plain words what the page is for and how to use it. Rewrite all explanation text in the app so it is clear. Privacy ledger: move its long text under the "i" and rewrite it. My model: keep its page text as it is, only add the "i" with a short note about the page itself (do not move its existing text). Review queue looks good; check for small improvements.
7. **Scroll to top** whenever a new page or a new Setup step is reached (Back/Next/segments, route change).
8. **Swipe navigation.** Swipe right/left moves through the app in order: Setup step back/forward, then (from the first Setup step) Journal, Learn, Do; inside a Learn card, left goes to the previous part first and only then to the previous tab. Must not fight the Learn pager (vertical), the horizontal parts inside a card, text selection, the day strip or typing. Needs an edge-aware design (decide order: Do, Learn, Journal, More pages) and a visible hint at first use; add a setting to turn it off.
9. **Setup and About me:** looks good; one more improvement pass only if clearly useful.
10. **Predictive text (the pasted n-gram spec) in every place where text is entered** (Journal first, then Setup text fields, notes): local, deterministic, no server cost, suggestion bar above the keyboard. Re-check the approach before building (docs/roadmap.md "Must include later").

Order suggested: 7, 1, 2, 4, 5, 6 (help sheets), 3, 8, 10. Release number stays 1.0.0 until the owner says the redesign is finished.

11. **Details sheet opened scrolled to the bottom** (owner, 2026-12-18): fixed in build v39 (focus goes to the sheet, scroll reset to the top). Every future help sheet must open at the top; the "i" sheets in point 6 use the same `openSheet`.

## Progress (2026-12-21)
- 1 DONE: pages already built are cached and shown at once (about 10 ms instead of 30 to 60 ms plus the fade on a fast machine; the fade is gone), then the fresh page replaces them only if it differs. `scripts/ui_tabs.mjs` measures it.
- 2 DONE: no "Load more cards" button; reaching the end card loads the next batch by itself (laptop off too) and slides on to the first new card; "Try again" only after a failed or empty load. `scripts/ui_endless.mjs` checks it.
- 7 DONE (earlier). Bench rebuild notes: `scripts/dev_seed.mjs` fills the dev library; visit the laptop `/learn` once so it builds today's batch.
- 4 DONE: five sizes; `ui_audit.mjs` and `ui_pager.mjs` run all five at 390/360/320. 5 DONE: one Appearance page, vibration strengths + test, spacing, motion, start page. 6 DONE: `cloud/app/help.js` + `test_help.mjs`. 3 DONE: Week rating/assign redesign. Build v40 (laptop sw v10).
- Left: 8 swipe navigation, 10 predictive text, 9 Setup extra pass. Advisor: build 8 as content-follows-finger, skip outer 24 px, inputs, dialogs, horizontal scrollers; 10 as a pure module + node tests, pills use pointerdown preventDefault, everything local, Clear suggestions button, one owner test step.
- 8 DONE (build v40): swipe navigation, `lib/swipenav.js` (+ `test_swipenav.mjs`), off switch in Appearance, Setup steps via `out.swipe`.
- 10 DONE on the phone (build v41): `lib/predict.js` (counts, decay, time-of-day/weekday weights, backoff, chaining; `test_predict.mjs`), `lib/suggestbar.js` (pills on the visual viewport, pointerdown keeps focus, setRangeText, compositionend), learned from saved journal entries only, "kv:predict" in the phone store. Real keyboard behaviour is untested here (checklist step 12).
- 9 (Setup extra pass): POSTPONED, not done; the Setup page got the five-size, swipe, suggestion and help-sheet work only.
