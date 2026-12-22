# Roadmap: what is built, what is next, what is parked

One place for everything the plan promised, so nothing is lost between milestones. Sources are the plan sections named in brackets. State as of release 1.0.0 (2026-12-17).

## Built and proven (M0 to M10b, plus the 1.0.0 remodel)
Journal and episode extraction, tracker ingest and fusion, Week and needs, the time ledger, the profile and setup wizard, Do (rule-based, also on the phone), the Learn feed with digests, quiz questions, recall, Thompson slot ranking, the review queue, the privacy ledger, My model, the cloud sync (phone works with the laptop off), the provider routine for public content, and the new look on both devices.

## Next, in order
1. **Your test of the 1.0.0 zip** (`docs/trip-a-checklist.md`), then I read `claude_logs.txt`.
2. **M11, an extended task** [5, 12.3]: one unattended full day, nightly `sqlite3 .backup`, the weekly metrics (hours against targets, helped rate, journal days, baseline against picks), a README, `smoke.ps1`.
3. **Resume and GitHub import, and learned proposals** [14.4, Trip D]: local Ollama only, nothing from the resume leaves the laptop; each proposal is confirm or reject, and learned entries can never set a class.
4. **Housekeeping, last:** remove the debug log (`claude_logs.txt`), the routine account move (postponed by you until everything else is done), and the PDF guide (always last).

## Parked on purpose (not in any milestone yet, each with its reason)
| Item | Where it is in the plan | State and what must happen first |
|---|---|---|
| **Video** (YouTube) in Learn | 13.3, 15.5, 15.7 | Postponed from v1. Rules already decided: official embed only, never downloaded or stored; every video is followed by quiz questions; finite batch first, infinite later. Needs first: the YouTube API quota and terms read, and a test of how Shorts-style embeds behave (unverified). It has no milestone number: it is the next big feature after M11 if you want it. The Learn tab is already a full-screen one-card-per-swipe feed (1.0.0), so a photo or video card is just a new kind of card in the same feed. |
| **Photos / images** | not in the plan | Never planned, so nothing was removed. Possible meanings: pictures on Learn cards, photo attachments in the journal, or a camera feed. Each is different work and privacy-wise a new decision. Tell me which you want and it becomes a planned item. |
| Native Android tracker app (own UsageStats instead of ActivityWatch plus Syncthing) | 11.2 idea 4 | Decide after the Android bucket proves reliable on your phone. |
| Server mode, accounts, friends' accounts, consent screens | 15.2, 15.7 | Only when a second person is real. Needs the legal check (DPDP) first. |
| Analytics aggregation and the question-quality review job | 15.7 | Designed and the schema written, nothing aggregates; one user gives nothing to read. |
| Do: free windows from timelines, links from a Do action to a Learn card | 13.1, 16.1 | Not in Do v0; Do links belong with the Learn work. |
| Per-area units ("4 problems") in the ledger | 13.5, 16.7 | Needs an extractor change and new tests. |
| Raspberry Pi or other always-on hub | 11.4, 12.1 | Dropped by you (it crashes when run 24x7); the cloud covers it. |
| iPhone friend | 10 | Journal and reading only, no tracker; stays parked while owner-only. |
| Free Cloudflare idle check (30 days) | 16.8 | A standing watch, read on a later trip. |
| UI items left out of the remodel | `docs/ux-plan.md` | Tab icons, Review count badge, My model steppers, Timeline as a vertical list, Do as rows, a theme button on the offline page. |

## Journal predictive text: BUILT on the phone in build v41 (owner decision 2026-12-18; laptop editor not done, see the question list in trip-a-checklist.md)
A local, deterministic (no AI) suggestion bar for the Journal editor on the phone: unigram, bigram and trigram counts with time-of-day and weekday weighting, age decay, backoff from trigram to bigram to prefix, optional two-word phrase chaining, up to 4 suggestion pills above the keyboard, cursor-aware insertion, native autocorrect and suggestions off on that field. The owner's full spec was pasted in chat on 2026-12-18.
- **Status:** required, not scheduled. NOT part of the redesign 2 work. Before building, re-check the whole approach (the owner asked for this): storage (IndexedDB on the phone, learned from the owner's own entries, never sent anywhere), speed budget (suggest in under 5 ms, updates off the typing path, learning in idle time), size of the store, what the laptop Journal editor does, privacy ledger wording, tests, and the keyboard-docked bar on real Android and iPhone keyboards.
- **Constraints to keep:** no server cost (runs on the phone only), no slowdown while typing (debounced, indexed lookups, small capped store), nothing leaves the phone, works offline, fits the phone CSP.
