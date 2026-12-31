// What each page is for, in plain words. One place, so the wording stays consistent and every page has an entry (a test checks that).
// Each entry: a title and short paragraphs. Shown in the bottom sheet behind the round "i" in the page header.
export const HELP = {
  do: {
    title: "About Do",
    text: [
      "Do suggests a few small actions for today. They come from the weekly targets you set in Setup and from how much time you have already spent on each area.",
      "Tap Done when you did it, Not now to leave it for later, or Not relevant if it does not suit you. Done and Not now hide that action for today; Not relevant hides it for a week.",
      "Do needs a weekly target for at least one area and a few days of journal entries before it can suggest anything.",
    ],
  },
  journal: {
    title: "About Journal",
    text: [
      "Write what you did today in your own words, with times if you remember them, for example: “9:00 to 10:30 practised graph problems”.",
      "Save and analyse sends it to your laptop, which turns it into a list of what you did and for how long. That list feeds Week, Timeline and Do.",
      "Your text stays on your devices. The copy in your cloud is locked with your passphrase and the cloud cannot read it.",
      "Use the day pills, or Other day, to write for an earlier day.",
      "While you type, up to four word suggestions appear above the keyboard. Tap one to insert it. They are learned from your own saved entries and live only on this phone; turn them off or clear them in App settings.",
    ],
  },
  week: {
    title: "About Week",
    text: [
      "A summary of the last seven days. For each area it compares the hours you spent with the weekly target you set.",
      "“Behind by 2 h” means you have done 2 hours less than planned so far. Time is counted only from days you journaled and days the tracker was on; days without either are not counted as zero.",
      "At the bottom you can rate how the week went and give a home to items that do not belong to an area yet. The laptop applies your choices the next time it syncs with this phone.",
    ],
  },
  timeline: {
    title: "About Timeline",
    text: [
      "One day, in order: what your journal and your devices say you did, with the length of each item.",
      "Pick a day at the top. Items without a clock time are listed under their own heading.",
    ],
  },
  status: {
    title: "About Status",
    text: [
      "Needful has three parts that must talk to each other: this phone, your cloud copy, and your laptop. This page shows whether they do.",
      "The sentence at the top says that everything works, or what to fix first. Sync now does everything in one go: it swaps data with your cloud, asks the laptop to import this phone\u2019s newest app-time data and to run its system check, then lists below which parts were done and which were not.",
      "The phone log records what happened on this phone (no journal text, no passwords). If something looks wrong, tap Copy log and send it.",
    ],
  },
  about: {
    title: "About Setup and About me",
    text: [
      "Your areas of life, the hours each one needs per week and your daily routine drive Do and Week. Topics and your goal are saved for later and do not change Learn yet.",
      "Go through the six steps once. You can come back at any time and change anything.",
      "Save sends the step to your laptop, which applies it the next time it syncs with this phone. Back and Next save a changed step first.",
    ],
  },
  review: {
    title: "About Review queue",
    text: [
      "Sometimes the laptop is not sure which area an activity from your journal belongs to, or has no area for it yet. Those items wait here.",
      "Confirm the area it suggests, or reject the item if it is wrong.",
      "If this page is empty, nothing needs your attention.",
    ],
  },
  privacy: {
    title: "About Privacy ledger",
    text: [
      "A record of everything that left your laptop in the last 7 days, so you can check Needful does what it promises.",
      "Your journals, tracker data and profile never leave your laptop unencrypted. Before anything goes to your cloud, the laptop locks it with your passphrase, and the cloud keeps locked files it cannot open.",
      "The cloud can still see that something was sent: the record names (they include a date for journal and timeline days), the sizes and the times.",
      "To fill Learn, the laptop visits public websites from a fixed list. Those requests never contain anything from your journal, tracker or profile.",
      "When this phone asks the cloud for new commands or library items, it sends only a position number, nothing about you.",
      "The word suggestions on the phone are learned from your saved journal entries and kept only in the phone's own storage. They are never sent, synced or written to the log.",
    ],
  },
  model: {
    title: "About Learn settings",
    text: ["This page controls where Learn’s articles come from, and shows what Needful has learned from your taps."],
  },
  appearance: {
    title: "About App settings",
    text: [
      "How the app looks and behaves on this device: look (theme, style, text size, spacing), movement and touch (motion, swiping, vibration), how it opens, videos in Learn, and typing suggestions.",
      "These choices stay on this device. They are not shared with your laptop or your other devices.",
    ],
  },
};
