# Learn feed: design plan (draft 2, reviewed with Opus, 2026-12-08)

**Subject and job.** One person's horizon-widening feed: digests of long reads, current facts, videos and shorts, quick quizzes. The job is to learn more per minute than a social feed does, and to end. It is an Instagram-like single scroll in which every post ends in a question and the day has a finish line.

## 1. The model: one feed, one envelope, typed slides
- The feed is ONE vertical scroll of **posts**. Up and down moves between posts; left and right moves between the **slides inside one post** (the Instagram carousel). A card is just a post with one slide; a digest is a post with several.
- Every post has the same envelope: header (publisher, date, slot label), the slide area, and a footer (Read the original, Helped / Meh / No, badge).
- Slide types, mixable in one post: `text` (one digest part, title + 60 to 90 words), `fact` (one number or claim with source and date), `quote`, `quiz` (always the LAST slide), `do` (one action line that links to Do), `video` (official YouTube embed, landscape or vertical short) and `image`.
- **Built now (L3, L4): `text`, `fact`, `quote`, `quiz`, `do`.** `video` and `image` are designed in, built in L5.

## 2. One contract, one renderer, one data model
- **Contract:** a post is JSON `{id, slot, format, slides:[{type, ...}]}`. Nothing else describes the feed.
- **Renderer:** one small vanilla JS module renders that JSON. The laptop `/learn` page and the phone app (Trip B) both use it. No build step, no second implementation. Native CSS scroll-snap does both axes; JS only draws the progress bar, handles keys and answers.
- **Data:** slides belong to the ITEM (public content, shared): one table `item_slide(item_id, idx, type, payload)` replaces the earlier `item_part`; the quiz bank hangs off the item too. A post is the existing `pick` row (it carries the slot and the date), and its outcome is `outcome`. No separate `post` table.

## 3. Two ways to look at the same feed (a toggle, never a second feed)
- **Snap:** one post fills the screen and scroll snaps from post to post. Best on the phone and for video.
- **Flow:** posts stack in a column and scroll freely. Best for reading on the laptop.
- Same data, order and progress. Default: Snap on the phone, Flow on the laptop; remembered per device. Desktop is a centred column about 520 px wide with a quiet side rail (today's progress and the slot legend). First phone test checks diagonal-swipe behaviour of horizontal slides inside vertical snap on Android.

## 4. Rules that keep it from becoming a doomscroll
- A day's feed is finite, about 10 posts; the last is an end card (what you learned today, quiz score, "Load more", "Done for today").
- **Gate (your rule from the plan, kept as the default):** a post is done after its quiz is answered, and only then does the feed offer the next one. My addition: a small **Skip** on each post, so a bad question never traps you. A skipped post counts as not done and is shown that way.
- No autoplay with sound, no infinite scroll, no streaks or counters that shame. Infinite scrolling comes only later, with a question after every item, as you decided.
- Format variety: at most two posts of one format in a row. Slot mix stays 4/3/3.

## 5. Look
- **Colour:** cool off-white page (#EDF0F3), ink text (#1B2238), and one colour per slot: amber (#C9821B) near a gap, teal (#1E7F78) your own areas, violet (#6B4FC2) outside your areas. Colour never carries the meaning alone: the slot is always also a text label, and the three are checked for colour-blind readers.
- **Progress bar:** a thin bar at the top of each post, split into one segment per slide (the story bar), coloured by slot. It doubles as a map of the post. This is the one memorable element; everything else stays quiet.
- **Type:** a serif for reading (Source Serif 4) with generous line height and a plain sans for the interface. Until the deferred polish pass this uses the system font stack; self-hosted font files are added then (needs your OK to download them).
- **Copy:** sentence case, no spaced "A · B · C" strings.

## 6. Behaviour and quality floor
- Keyboard: up and down move posts, left and right move slides, `Q` focuses the quiz. (Space is left to the browser's own scroll.) Visible focus; `prefers-reduced-motion` turns off the slide transition.
- Text: lines under 70 characters, 17 to 18 px body on the phone.
- Credit on every post: publisher, "Read the original" link, and "digest by Needful (AI)".
- Video (L5): poster until tap, `youtube-nocookie`, one `frame-src` CSP exception; the Shorts embed is unverified, fallback is an "Open in YouTube" link.
- Images: typographic slides only for now. Linking publisher images means third-party requests, a CSP exception and an unclear copyright position.

## 7. Next
Build order inside Learn: L3 (page text, digest into `text` slides) and L4 (badge, quiz bank, `quiz` slide), rendered by the shared module in Snap and Flow; Trip B then serves the same module from the cloud. The design pass proper (type files, spacing, review) uses `frontend-design`, `web-design-guidelines` and `dataviz` when the feed works.
