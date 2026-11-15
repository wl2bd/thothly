// "Find in book": the reader shows one chapter at a time, so the browser's own
// find never sees the rest of the book. This searches every chapter's visible
// text, ignoring case and accents ("stoicisme" finds "Stoïcisme").
import { blockText, parseBlocks } from "./md-blocks.ts";

export type Hit = { chapter: number; count: number; snippet: string };

const MIN_QUERY = 2;
const CONTEXT = 20;

// One character at a time, so every folded character still knows where it
// came from: "ï" folds to "i", "ﬁ" to two letters. Lowercased alone, a capital
// sigma can't know it ends a word, so both sigmas fold to one.
function fold(text: string): { folded: string; from: number[] } {
  let folded = "";
  const from: number[] = [];
  for (let i = 0; i < text.length; i++) {
    const f = text[i].normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase().replace(/ς/g, "σ");
    folded += f;
    for (let k = 0; k < f.length; k++) from.push(i);
  }
  return { folded, from };
}

// Whether a query is long enough to search; shorter, the contents stay.
export function findActive(query: string): boolean {
  return fold(query.trim()).folded.length >= MIN_QUERY;
}

type Folded = { text: string; folded: string; from: number[] };

function prepare(text: string): Folded {
  return { text, ...fold(text) };
}

function ranges({ folded, from }: Folded, query: string): [number, number][] {
  const q = fold(query.trim()).folded;
  if (q.length < MIN_QUERY) return [];
  const out: [number, number][] = [];
  for (let at = folded.indexOf(q); at !== -1; at = folded.indexOf(q, at + q.length)) {
    out.push([from[at], from[at + q.length - 1] + 1]);
  }
  return out;
}

// Every match of `query` in `text`, as [start, end) offsets into `text` itself,
// for highlighting in the page.
export function matchRanges(text: string, query: string): [number, number][] {
  return ranges(prepare(text), query);
}

// Each chapter's visible text, read and folded once per book rather than per
// key pressed in the find field.
export function chapterTexts(chapters: { body: string }[]): Folded[] {
  return chapters.map((c) => prepare(blockText(parseBlocks(c.body))));
}

export function findInTexts(texts: Folded[], query: string): Hit[] {
  return texts.flatMap((t, chapter) => {
    const found = ranges(t, query);
    return found.length ? [{ chapter, count: found.length, snippet: snippet(t.text, found[0]) }] : [];
  });
}

export function findInBook(chapters: { body: string }[], query: string): Hit[] {
  return findInTexts(chapterTexts(chapters), query);
}

// The first match with a few words either side, on one line, cut at words.
function snippet(text: string, [start, end]: [number, number]): string {
  const line = (s: string) => s.replace(/\s+/g, " ");
  let before = line(text.slice(Math.max(0, start - CONTEXT), start));
  let after = line(text.slice(end, end + CONTEXT));
  const cutBefore = start > CONTEXT;
  const cutAfter = end + CONTEXT < text.length;
  // A cut that lands inside a word drops the piece; one on a space keeps all.
  if (cutBefore && /\S/.test(text[start - CONTEXT - 1])) before = before.replace(/^\S*\s?/, "");
  if (cutAfter && /\S/.test(text[end + CONTEXT])) after = after.replace(/\s?\S*$/, "");
  return `${cutBefore ? "…" : ""}${before}${line(text.slice(start, end))}${after}${cutAfter ? "…" : ""}`.trim();
}
