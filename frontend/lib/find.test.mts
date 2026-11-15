// Run with: node --test lib/find.test.mts
import { test } from "node:test";
import assert from "node:assert/strict";

import { findInBook, matchRanges } from "./find.ts";

test("matches ignore case and accents, and point into the original text", () => {
  assert.deepEqual(matchRanges("Le Stoïcisme, STOICISME.", "stoicisme"), [
    [3, 12],
    [14, 23],
  ]);
});

test("each chapter with a match is listed with its count; the others are left out", () => {
  const chapters = [
    { body: "Zeno taught in Athens. Athens again." },
    { body: "Nothing here." },
    { body: "## Athens\n\nThe city." },
  ];
  assert.deepEqual(
    findInBook(chapters, "athens").map(({ chapter, count }) => ({ chapter, count })),
    [
      { chapter: 0, count: 2 },
      { chapter: 2, count: 1 },
    ],
  );
});

test("only the text a reader sees is searched: not link targets or markup", () => {
  const chapters = [{ body: "See [the porch](https://en.wikipedia.org/wiki/Stoa) and **more**." }];
  assert.deepEqual(findInBook(chapters, "wikipedia"), []);
  assert.equal(findInBook(chapters, "the porch")[0]?.count, 1);
  assert.deepEqual(findInBook(chapters, "**"), []);
});

test("footnotes count: they are printed at the chapter's end", () => {
  const chapters = [{ body: "Text.[^c1fn1]\n\n[^c1fn1]: Diogenes Laertius, Lives." }];
  assert.equal(findInBook(chapters, "laertius")[0]?.count, 1);
});

test("the snippet shows the first match in its sentence, cut at words", () => {
  const body =
    "The school was founded by Zeno of Citium in Athens in the early third century BC, and it lasted for centuries.";
  const [hit] = findInBook([{ body }], "citium");
  assert.equal(hit.snippet, "…founded by Zeno of Citium in Athens in the…");
});

test("a word the context window starts or ends on exactly is kept whole", () => {
  const [hit] = findInBook([{ body: "one two three four five six seven zeno eight nine ten eleven" }], "zeno");
  assert.equal(hit.snippet, "…four five six seven zeno eight nine ten…");
});

test("ligatures and the Greek final sigma fold like their plain letters", () => {
  assert.deepEqual(matchRanges("ﬁne", "fine"), [[0, 3]]);
  assert.deepEqual(matchRanges("ΟΔΟΣ", "οδός"), [[0, 4]]);
});

test("a match near the start or end gets no ellipsis on that side", () => {
  assert.equal(findInBook([{ body: "Zeno taught here." }], "zeno")[0].snippet, "Zeno taught here.");
});

test("a query under two letters finds nothing", () => {
  assert.deepEqual(findInBook([{ body: "a b c" }], "a"), []);
  assert.deepEqual(findInBook([{ body: "a b c" }], "  "), []);
});
