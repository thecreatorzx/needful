# Needful: your steps for this zip (2026-12-21, redesign 2, phone v45)

Only the steps for THIS zip. Never paste a token or passphrase anywhere. About 10 minutes, then use the app normally. The change summary is at the very end of this file.

## Part 1. Update (in this order)

**1. Laptop.** DO: close Needful if it is running. Extract `needful.zip` over `S:\CodeBase\needful` and choose Replace. SEE: no error; your `data` folder is untouched.

**2. Cloud.** DO (PowerShell): `powershell -ExecutionPolicy Bypass -File S:\CodeBase\needful\scripts\windows\deploy_worker.ps1`. SEE: it ends with your address and no red text.

**3. Start the laptop app.** DO: `cd S:\CodeBase\needful` then `uv run needful`. Leave it running. SEE: the app opens at its usual address with no red error.

**4. Phone.** DO: swipe the installed Needful away, open it, wait 10 seconds, open it again. SEE: More, then Status and help, ends with "Needful 1.0.0 (build v45)". IF it still shows an older build: swipe the app away and open it once more (the new files load on the second open).

## Part 2. Try the new things (about 5 minutes)

**5. Tab speed.** DO: tap Do, Learn, Journal, Do, Learn, Journal quickly, about ten taps in five seconds. SEE: every tap shows its page at once with no fade, and you end on the page you tapped last.

**6. Learn never ends.** DO: open Learn and swipe up to the last card. SEE: no "Load more cards" button; the end card says "Loading more cards..." and then slides on to the first new card. (With the laptop off it shows a "Try again" button instead.)

**6b. Fast scrolling.** DO: swipe through Learn cards as fast as you can until you pass the last one. SEE: if the next cards are not there yet, the last card is a loading card (spinner and a faint card outline) until they arrive, then the view slides to the first new card. Loading starts three cards before the end, so most of the time you will not see it.

**7. Text sizes.** DO: More, Appearance, then tap the five letters from the smallest to the largest. SEE: the sample text changes at once. DO: open Do, Learn, Journal, Setup and Status at the smallest and largest size. SEE: no button text breaks over two lines, nothing runs off the screen, Helped / Meh / No / Skip stay readable.

**8. Appearance.** DO: on the Appearance page try Spacing, Motion, "Open the app on" (then close and reopen the app), and Vibration: tap Light, Medium, Strong and "Try the vibration". SEE: you can feel the three strengths differ. IF Strong is still too weak: tell me and I will add a longer pattern.

**8b. Styles.** DO: More, Appearance, Style: try Teal, Orange and Spider-Man, in Light and Dark. SEE: Orange changes only the accent colour. Spider-Man is one comic style: a crimson header strip with an ink rim and a halftone, yellow caption labels, framed panels with a hard shadow, an ink tab bar with a crimson edge, a hero bust on Do. IF something is hard to read or looks wrong, tell me which page and light or dark.

**9. The round "i" on every page.** DO: on Journal, Week, Status, Setup, Privacy and Appearance tap the round "i" next to the title. SEE: a sheet with a plain explanation, starting at its top; Close works. SEE: Privacy has only a short line under the title now; the rules are inside the "i".

**10. Week.** DO: More, Week. SEE: "How did this week go?" is one row per area with a 1 to 5 control and a word below ("Good", "Fine"...); "Which area was this?" (when it appears) shows the text with area chips under it.

**11. Swipe between pages.** DO: on Do drag the page to the LEFT; then to the RIGHT. Try the same on Journal and inside Setup (it moves one step and saves a changed step first). Try dragging on a Learn card's text (it moves to the next part, never leaves Learn by surprise), and in the Journal writing box. SEE: the page changes only when you swipe on plain areas; typing and selecting text are untouched; More, Appearance, Swipe, Off turns it off.

**12. Word suggestions (needs the real phone keyboard).** DO: open Journal, save two or three real entries over a day or two (Save and analyse), then tap the writing box and type "today I prac" and a few words. SEE: up to four word pills right above the keyboard; tapping one inserts the word and a space (the word you were typing is replaced, not doubled) and the keyboard stays open; while you are in the middle of a word the keyboard may still be "composing" it, so also try tapping a pill right after a space and after a few letters; the keyboard's own correction bar may still show above mine (a web page cannot hide it): tell me if the two bars get in each other's way, and which keyboard you use. They also work in the Setup text fields. DO: More, Appearance: Word suggestions Off, and "Clear learned suggestions". SEE: the bar disappears / starts again empty.

**12b. Laptop.** DO: on the laptop open Journal, write a few words and press Tab when a suggestion line appears under the box (Tab adds the first word; with no suggestion Tab moves on as usual). DO: open Learn and scroll to the end. SEE: no "Load more" button; a loading card, then more cards.

## Part 3. Use it normally, then send the log

**12c. Buttons feel and look pressed (new).** DO: tap Helped / Meh / No on a Learn card, Done on Do, Save in Journal and Setup, Sync now on Status. SEE: every control dips while pressed and you feel a light tick; Meh and No highlight at once (no second tap); a slow button dims, shows a spinner and says "Saving…" or "Syncing…", then gets a green ring and a double pulse when it worked (red ring and a long buzz if it failed). Vibration is now Light unless you turned it off (More, Appearance, Vibration).

**12d. One Sync now (new).** DO: More, Status and help, tap the single "Sync now" button. SEE: it dims with a spinner ("Syncing…"; up to about 40 seconds if the laptop is slow), then a list under it: "Last sync hh:mm: N of 4 parts done" with Phone and cloud, Laptop, Phone app-time data, System check, each marked DONE, FAILED or NOT DONE with the reason (for example "the laptop is not connected, so it runs when it is back"). This works away from home through the cloud. The laptop has the same single button, "Sync and check now".

**12e. Swiping through More (new).** DO: on Journal swipe left repeatedly. SEE: Week, Timeline, Status, Review, Privacy, My model, Appearance, Setup (the order of the menu), with More lit all the time; swipe right goes back through the same list. Setup moves a step first, then on to the neighbour page.

**12f. Spider-Man (new look).** DO: Appearance, Style, Spider-Man (Effects Lively, Sounds On). SEE: a comic callout (THWIP!, SNAP!) bursts when an action finishes and THIZZZ! when one fails, with a short synthesised sound (nothing downloaded; a tick on every press); the bust on Do squints; the corner spider crawls in bursts, and tapping it sends it off with ZIP! and it drops back in on a thread; the first visit of a page pops its top blocks with cyan and magenta print ghosts; the swipe web whips back when you let go; Learn progress is a braided thread that twangs when it grows. The Spider-Man bust on Do has faces: squint (worked), glare (failed), wide eyes and a hop (you tapped a spider), a glance the way you swiped, a happy squint and a droop (back online or offline), an excited double hop on the last Learn card, a blink every few seconds and dozing off after 90 s of nothing (touch wakes it). Callouts appear beside the button you pressed. Calm or Reduce motion switches the animations off (sounds have their own switch). Learn card text starts at your chosen text size and only shrinks if a part would not fit.

**13. A normal day.** DO: write your journal, tap Done or Not now on Do, answer Learn cards.

**14. Report.** DO (second PowerShell window): `cd S:\CodeBase\needful` then `uv run python scripts\claude_report.py`. Then send me `S:\CodeBase\needful\data\claude_logs.txt`. If the laptop was off for part of the day, also tap Copy log on the phone (More, Status and help, Phone log).

## Decided with you today

- Swipe: dragging right goes to the previous page (built). Laptop Learn is endless too (built). Word suggestions on the laptop: Tab accepts (built). Styles: Teal, Orange and Spider-Man (built; more character themes later, tell me which). Gboard cannot take suggestions from a web page, so on the phone the bar above the keyboard stays (it appears when you tap into the field).

## Questions for you (answer when you are back; none blocks the build)

- Spider-Man is now ONE style (the four looks and the "Mix" setting are gone, by your decision). All art is drawn for this app and all sounds are synthesised, so there are no sound or image files to license.


## Standing notes

- The release number stays 1.0.0 until you say the redesign is finished.
- Later, not part of this test: a full unattended day and nightly backup (M11), the resume and GitHub imports, the routine account move (last), the PDF guide (last).

## What changed in this zip (summary, read only if you want to; no steps here)

1. **Instant tab switching:** a page you already opened is kept and shown at once (about 10 ms; the fade is gone); the fresh version replaces it only if something changed. Scroll positions (Journal day strip, the log box) come back too.
2. **Endless Learn:** "Load more cards" is gone. Reaching the last card loads the next batch by itself and slides to it. Only the card in view and its neighbours are measured, so a long feed stays smooth.
3. **Five text sizes** (Very small to Very large) with a sample line; all pages checked at 390 and 320 px at every size for sideways overflow, broken button labels and clipped text. Fixed: Helped / Meh / No / Skip, Setup buttons, tab labels, Learn "Read more" at the smallest screen.
4. **One Appearance page** (Status now only links to it): theme, text size, spacing, motion, start page, vibration with Light / Medium / Strong and a test button. Every default is how the app looked before.
5. **Round "i" on every page** with plain help text kept in one file (a test checks every page has an entry). Privacy rules moved under its "i".
6. **Week:** ratings as a compact 1 to 5 control with a word; assigning an area uses chips under the text.
7. **A form you are filling in is no longer redrawn by a background sync** (tapped choices and numbers survive).
8. **Swipe navigation** (Do, Learn, Journal, Setup steps) with an off switch in Appearance; the browser's own sideways "go back" swipe is turned off so it cannot fight it.
9. **Word suggestions** (Journal and Setup text fields): learned only from your saved journal entries (counts of words, pairs and triples, newer and same-time-of-day habits count more, capped size), kept only in the phone's storage, never sent, synced or logged; four pills above the keyboard; tapping keeps the keyboard open; off switch and Clear button in Appearance; keyboard autocorrect is turned off in those fields while it is on.
10. **Laptop Learn is endless** (loading card, no Load more) and **laptop Journal word suggestions** (Tab accepts, learned in the browser from this laptop's saved entries, "Forget suggestions" button).
11. **Styles:** Teal (original) and Orange (you confirmed these two), Spider-Man (own drawn webs that sway, a swinging spider, halftone dots, comic outlines, THWIP! burst, four looks mixed per page; light and dark; respects Reduce motion).
12. **Spider-Man effects, trimmed by review:** kept the page slide + thread, first-visit panel pop, swipe web stretch, THWIP! with sound, the rare spider walk, thread-style progress bars. Cut because they were heavy, invisible or unwanted: parallax webs (a style recalculation per scroll frame), spider-sense tingle (fired on any slow tap), web shot and card bounce (the page redraws a moment later, so it was never seen), progress bar transition (the bar is rebuilt each time). Page effects are skipped on Learn and when you hop between tabs quickly. Measured under a 4x slower CPU: tab switches take the same time as in Teal and there are no long tasks.
13. **Setup polish (from screenshots):** "Still needed" is a separate amber to-do instead of part of the step counter; example text in the empty fields (areas, topics, goal, moments); the hours field shows 0 instead of looking empty; "Not set" choices say "Tap one to choose."; the routine step shows one empty moment with an "Add another moment" button instead of three empty rows.
14. **Owner fixes from the v43 test:** Status has ONE "Sync now" button on the phone and one "Sync and check now" on the laptop; the phone one swaps data with the cloud, asks the laptop to import the phone's app-time data and run its check, then lists which of the four parts were done; swipes follow the whole menu order and More stays lit; the web line of a swipe sits on the tab bar edge; card text follows the text size; the spider crawls and runs from a tap, plus an original hero drawing on Do; pressed state, spinner and busy text, success/failure ring and vibration on every button; Learn ratings show at once; Appearance help lists all settings.
15. **Fewer buttons:** Status lost its duplicate list of page links, "Setup and About me" button and "Clear log"; Week shows the Review queue link only when something waits there; Do shows one "Write" day button instead of up to four; Setup steps 1 to 5 have Back and Next only (they save a changed step; Save remains on step 6). Kept on purpose: the round "i", the Learn rating row, Back/Next, steppers and segments in settings. Laptop buttons are unchanged apart from the merged "Sync and check now" (the Learn Snap/Flow switch and Journal Clear are features, tell me if you want them gone).
16. **Checks added:** a tap-every-button test (275 controls on 16 pages: no dead controls found; the only quiet ones are the current tab/step and an already-chosen radio), swipe-order tests, tab timing under a 4x slower CPU, an endless-Learn test, a behaviour test, a five-size audit. Pages stay on scroll-to-top when you change page or step.
