# Spider-Man style: rules for any UI work (imported from the project Claude.md)

Adopted 2026-12-21. One cohesive "Full Spider-Verse" theme (Light and Dark) beside `teal` and `orange`. The four sub-looks (`classic`, `amazing`, `rivals`, `iron`, "Mix", `data-sv`) are being retired by the upgrade; until that pass is done, do not add to them.

## 1. Hard guardrails (PWA, strict CSP, isolation)
- Keep every working flow, the haptics (Light by default, Off respected) and the bundled Nunito font (`cloud/app/fonts/`). No CDN fonts, no system-font fallback as a design choice, no external requests.
- Scope every Spider-Man rule under `:root[data-style=spidey]` (plus `[data-page=...]` when useful). Never change `teal` or `orange`.
- Phone CSP: no inline script, no `<style>`, no HTML `style="..."` attributes, no `eval`, no `innerHTML`, no `fetch` in `theme.js`. New theme code uses CSS classes, Web Animations (`el.animate()`) or constructable stylesheets. Existing non-theme code (`lib/pager.js`, `lib/feed.js`, `lib/suggestbar.js`) writes `el.style.*` through the CSSOM, which the CSP allows; leave it alone, and do not add more of it to theme code.
- Art is original local SVG in `cloud/app/themes/` only (see `CREDITS.txt`).
- Shared files stay byte-identical (`app.css`, `theme.js`, `feed.js`, `predict.js`, `suggestbar.js`, `themes/*` in `src/needful/api/web/static/`). `sw.js` precache lists every `/themes/*` file in use, and `V` equals `version.js` SHELL; bump both on every shipped change (laptop `static/sw.js` too).
- Every test stays green: pytest, `cd cloud && node --test test_*.mjs libcontract.mjs`, `scripts/ui_smoke.mjs`, `ui_behave.mjs`, `ui_buttons.mjs`, `ui_audit.mjs` (contrast >= 4.5:1 in Light and Dark at all five text sizes, 320 and 390 px, no sideways overflow, tap latency < 150 ms), `ui_tabs.mjs` at 4x CPU (no long tasks).

## 2. Visual architecture
- Light "Comic Print Day": paper `#F8F9FA`, ink `#0B0D12`, crimson `#E62429`, royal blue `#0D47A1`. Dark "Spider-Verse Night": canvas `#0B0D12`, panels `#151923`, crimson `#FF2A38`, electric cyan `#00F0FF`.
- Angled comic panels: colour-blocked hero/status strips, skewed caption headers (`skewX(-6deg)` with counter-skewed text), chamfered `clip-path` cuts. Never put `clip-path` and an outer `box-shadow` on the same element: use a two-layer pseudo pattern (`::before` ink polygon offset 4px, `::after` coloured surface) or clip an inner band. `overflow-x: clip` on outer shells.
- Textures: masked Ben-Day halftone on 1-2 static header bands per page only (never on scrolling list cards), diagonal ink hatching on progress tracks and dividers. Body text sits on clean backgrounds.
- Lettering: strong scale contrast, tight uppercase display tracking, hard ink text-shadows on headings/stats/CTAs; body copy stays plain and legible.
- SVGs (`web.svg`, `spidey-bust.svg`; the spider is drawn inline by `theme.js`, `spiderSvg()`) drawn with comic ink craft (varied stroke weights, ink shadow shapes, clean silhouettes).

## 3. Motion (transform and opacity only; 60 fps; 4x CPU budget)
No `backdrop-filter`, no `feGaussianBlur`/`feTurbulence`, no permanent `will-change`. Pause while a text field has focus; stop in Calm and Reduce motion.
1. Stamp press: static backing shadow, `:active` moves only `translate3d(3px,3px,0)` in 90-120 ms; targets >= 48 px.
2. One pooled fixed SVG starburst overlay for comic callouts (THWIP!/SNAP!, THWACK!/ZING!, ZIP!, THIZZZ!), 2-frame flash, spring overshoot ~240 ms.
3. First visit of a page: CMYK print-pass pop-in on the top 3-4 blocks only.
4. Spider: 8-keyframe burst-and-pause crawl; tap = scurry (ZIP!), returns after 7 s on a silk dragline with a damped pendulum; the ~5 minute bottom walker stays on Do, Week, Status.
5. Progress: braided silk fill scaled with `scaleX`, 220 ms pluck on gain.
6. Swipe web: ignore touches within 24 px of either edge, `touch-action: pan-y`, an SVG strand anchored where the finger went down (inked rosette, white silk, cyan glint, tip dot), sagging when short and taut when long, recoiling if released early; page swing skipped on Learn and fast tab hops.
7. Do bust: inline SVG so the eyes can squint or widen on completion or error.

## 4. Audio (Web Audio only, zero fetch)
Lazy `AudioContext` on the first gesture, `resume()` when suspended, silent failure, honour Sounds Off, Calm, Reduce motion and typing. Gains ramp to 0.0001, never 0; one cached noise buffer; >= 35 ms rate limit.
- Tier 3 tick (< 50 ms) on taps. Tier 2 (120-230 ms): THWIP shoot-flight-stick with +-5% pitch jitter, zip, falling buzz for errors. Tier 1 (300-420 ms): rising chord C5-E5-G5-C6 plus a double snap for milestones.

## 5. Tools
Verify with Playwright (already used here) at 320x667 and 390x844, Light and Dark, 4x CPU for long tasks. Third-party skills or MCP servers are not installed without the owner's explicit yes.
