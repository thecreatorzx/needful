// Dev bench: puts made-up articles into the dev cloud's library (so the laptop pulls them and Learn has cards). Throwaway data only.
//   node scripts/dev_seed.mjs [count] [cloud url]
import { readFileSync } from "node:fs";
const n = Number(process.argv[2] || 30),
  base = process.argv[3] || "http://127.0.0.1:8799",
  TOKEN = "dev-routine-token-0123456789abcdef";
const cases = JSON.parse(readFileSync(new URL("../tests/fixtures/digest/cases.json", import.meta.url), "utf8"));
const good = cases.find((c) => c.name === "good");
const items = Array.from({ length: n }, (_, i) => ({
  url: `https://blog.example/story-${i + 1}`,
  title: `Bench story ${i + 1}`,
  publisher: "Tech Weekly",
  published: "2026-12-14",
  source_text: good.text,
  parts: good.raw.parts,
  fact: good.raw.fact,
  action: good.raw.action,
  questions: good.raw.questions,
}));
let ok = 0;
for (let i = 0; i < items.length; i += 4) {
  // the cloud caps one request, so a few articles at a time
  const r = await fetch(base + "/v1/library/submit", {
    method: "POST",
    headers: { authorization: "Bearer " + TOKEN, "content-type": "application/json" },
    body: JSON.stringify({ items: items.slice(i, i + 4) }),
  });
  const j = await r.json().catch(() => ({}));
  ok += (j.approved || []).length;
  if (!r.ok) {
    console.log(r.status, JSON.stringify(j).slice(0, 120));
    break;
  }
}
console.log("approved", ok, "of", items.length);
