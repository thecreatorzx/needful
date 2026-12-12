import test from "node:test";
import assert from "node:assert/strict";
import { claimsOf, wholeToken } from "./library.js";

const SRC = "In 2024 the bank held the policy rate at 4.5% and raised capital reserves to 1,200 crore for the year.";
const mk = (text, figure, cited_url = null) => ({ text, figure, cited_url });

test("a figure must be a whole token in the article, not part of a longer number", () => {
  assert.ok(wholeToken(SRC, "4.5%") && wholeToken(SRC, "1200 crore") && wholeToken(SRC, "2024"));
  assert.ok(!wholeToken(SRC, "4"));      // inside 2024 and 4.5%
  assert.ok(!wholeToken(SRC, "45%"));
  assert.ok(!wholeToken(SRC, "202"));
});

test("claims need a digit in the figure, two real words, and a figure not already used", () => {
  const got = claimsOf([
    mk("The bank held the policy rate at 4.5% this year", "4.5%"),
    mk("A repeat of the same rate figure", "4.5%"),                     // same figure again
    mk("Policy", "2024"),                                              // fewer than two meaningful words
    mk("The bank raised its reserves a lot", "reserves"),              // no digit in the figure
    mk("It happened in the year", "4"),                                // "4" is only inside other numbers
    mk("Capital reserves were raised to 1,200 crore", "1,200 crore"),
  ], SRC, "https://blog.example/a");
  assert.deepEqual(got.map((c) => c.figure), ["4.5%", "1,200 crore"]);
});

test("at most three claims, own-site and non-https links are dropped", () => {
  const src = "Rates 1.5% then 2.5% then 3.5% then 4.5% in the period of study conducted.";
  const got = claimsOf(["1.5%", "2.5%", "3.5%", "4.5%"].map((f) => mk("Rates moved to " + f + " in the study period", f, "http://insecure.example/x")), src, "https://x.example/a");
  assert.equal(got.length, 3);
  assert.ok(got.every((c) => c.cited_url === null));
  const own = claimsOf([mk("Rates moved to 1.5% in the study period", "1.5%", "https://www.x.example/b")], src, "https://x.example/a");
  assert.equal(own[0].cited_url, null);
});
