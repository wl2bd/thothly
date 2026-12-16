import assert from "node:assert/strict";
import { test } from "node:test";

import { countWords, splitBook } from "./book-md.ts";

test("chapters come back by title, without the front matter or the attribution block", () => {
  const md = [
    "# Sources {.front-matter}",
    "- [A](https://a)",
    "# Préface {.front-matter}",
    "Bienvenue.",
    "# Stoïcisme {lang=fr}",
    "::: {.source-attribution}",
    "*Source: https://a*",
    ":::",
    "",
    "Le texte.",
    "# Second",
    "Body two.",
  ].join("\r\n");
  assert.deepEqual(splitBook(md), [
    { title: "Stoïcisme", body: "Le texte." },
    { title: "Second", body: "Body two." },
  ]);
});

test("a book from before the front-matter marker still skips its English headings", () => {
  assert.deepEqual(splitBook("# Sources\n\n- x\n\n# Preface\n\nHi.\n\n# A\n\nBody."), [
    { title: "A", body: "Body." },
  ]);
});

test("words are counted on whitespace", () => {
  assert.equal(countWords("  one two\nthree "), 3);
  assert.equal(countWords("   "), 0);
});

test("a chapter carries the link to its original, read from its attribution", () => {
  const md = [
    "# A post",
    "::: {.source-attribution}",
    "*Source: [https://quillnotes.example/p/a](https://quillnotes.example/p/a)* | *Author: Q*",
    ":::",
    "Text.",
  ].join("\n");
  assert.deepEqual(splitBook(md), [
    { title: "A post", body: "Text.", source: "https://quillnotes.example/p/a" },
  ]);
});

test("an original whose URL holds parentheses keeps them, closing one included", () => {
  const url = "https://en.wikipedia.org/wiki/Transformer_(deep_learning_architecture)";
  const md = [
    "# Transformer (deep learning architecture)",
    "::: {.source-attribution}",
    `*Source: [${url}](${url})* | *Author: Wikipedia contributors*`,
    ":::",
    "Text.",
  ].join("\n");
  assert.equal(splitBook(md)[0].source, url);
});

test("a chapter edited from speech is marked, in whatever language the book says it", () => {
  const book = (note: string) =>
    ["# A talk", "::: {.source-attribution}", `*Source: [https://a](https://a)* | *Author: M*${note}`, ":::", "Text."].join("\n");
  assert.equal(splitBook(book(" | *Edited from speech*"))[0].edited, true);
  assert.equal(splitBook(book(" | *Texte édité d'après l'oral*"))[0].edited, true);
  assert.equal(splitBook(book(""))[0].edited, undefined);
});
