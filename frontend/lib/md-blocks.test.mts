// Run with: node --test lib/md-blocks.test.mts
import { test } from "node:test";
import assert from "node:assert/strict";

import { outline, parseBlocks } from "./md-blocks.ts";

test("a fenced code block is one block, blank lines and # lines included", () => {
  const md = "Intro.\n\n```\nz ← f(x)\n\n# not a heading\n    indented\n```\n\nAfter.";
  assert.deepEqual(parseBlocks(md), [
    { t: "paragraph", text: "Intro." },
    { t: "code", text: "z ← f(x)\n\n# not a heading\n    indented" },
    { t: "paragraph", text: "After." },
  ]);
});

test("a heading is its own block even with no blank line after it", () => {
  assert.deepEqual(parseBlocks("## Title\nFirst sentence\nsecond line."), [
    { t: "heading", level: 2, text: "Title" },
    { t: "paragraph", text: "First sentence second line." },
  ]);
});

test("a blockquote holds its own blocks", () => {
  assert.deepEqual(parseBlocks("> First *line*\n> goes on.\n>\n> Second."), [
    {
      t: "quote",
      blocks: [
        { t: "paragraph", text: "First *line* goes on." },
        { t: "paragraph", text: "Second." },
      ],
    },
  ]);
});

test("a list item keeps its nested list and its indented paragraph", () => {
  const md = "- Family\n  - Derived\n- Version\n\n  More on versions.\n- Stage";
  assert.deepEqual(parseBlocks(md), [
    {
      t: "list",
      ordered: false,
      items: [
        { text: "Family", blocks: [{ t: "list", ordered: false, items: [{ text: "Derived", blocks: [] }] }] },
        { text: "Version", blocks: [{ t: "paragraph", text: "More on versions." }] },
        { text: "Stage", blocks: [] },
      ],
    },
  ]);
});

test("numbered lists, figures and tables", () => {
  const md = "1. One\n2. Two\n\n![Cap with [a](https://a.test).](https://x.test/i.png)\n\n| A | B \\| c |\n| --- | --- |\n| 1 | 2 |";
  assert.deepEqual(parseBlocks(md), [
    { t: "list", ordered: true, items: [{ text: "One", blocks: [] }, { text: "Two", blocks: [] }] },
    { t: "figure", caption: "Cap with [a](https://a.test).", src: "https://x.test/i.png" },
    { t: "table", head: ["A", "B | c"], rows: [["1", "2"]] },
  ]);
});

test("a line opening with a year is a paragraph, not a list", () => {
  assert.deepEqual(parseBlocks("1999. A year that opens a sentence\nand goes on."), [
    { t: "paragraph", text: "1999. A year that opens a sentence and goes on." },
  ]);
});

test("a footnote definition is a note block, its indented paragraphs with it", () => {
  const blocks = parseBlocks("Text[^c1fn1].\n\n[^c1fn1]: One *a*.\n\n    Two.\n\n[^c1fn2]: Three.");
  assert.deepEqual(blocks, [
    { t: "paragraph", text: "Text[^c1fn1]." },
    {
      t: "note",
      label: "c1fn1",
      blocks: [
        { t: "paragraph", text: "One *a*." },
        { t: "paragraph", text: "Two." },
      ],
    },
    { t: "note", label: "c1fn2", blocks: [{ t: "paragraph", text: "Three." }] },
  ]);
});

test("the outline lists the main headings, numbered among every heading", () => {
  const md = "Intro.\n\n## Origins\n\nText.\n\n### Founding\n\nMore.\n\n## Decline\n\nEnd.";
  assert.deepEqual(outline(parseBlocks(md)), [
    { index: 0, text: "Origins" },
    { index: 2, text: "Decline" },
  ]);
});

test("the outline's level is the highest one the chapter uses", () => {
  assert.deepEqual(outline(parseBlocks("### One\n\nA.\n\n#### One.1\n\n### Two")), [
    { index: 0, text: "One" },
    { index: 2, text: "Two" },
  ]);
});

test("an outline entry is plain text: markup, links and note calls dropped", () => {
  assert.deepEqual(outline(parseBlocks("## The *Iliad* and [Homer](https://x.org/h)[^c1fn2]")), [
    { index: 0, text: "The Iliad and Homer" },
  ]);
});

test("headings quoted or inside code are not in the outline", () => {
  const md = "> ## Quoted\n\n```\n## Code\n```\n\n## Real";
  assert.deepEqual(outline(parseBlocks(md)), [{ index: 0, text: "Real" }]);
});

test("a heading with no text left is skipped but still counted", () => {
  assert.deepEqual(outline(parseBlocks("## [^c1fn1]\n\nA.\n\n## Real\n\nB.\n\n## Also")), [
    { index: 1, text: "Real" },
    { index: 2, text: "Also" },
  ]);
});

test("a chapter without headings has no outline", () => {
  assert.deepEqual(outline(parseBlocks("Just text.\n\nMore text.")), []);
});
