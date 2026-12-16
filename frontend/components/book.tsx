"use client";

import { Kbd, KeyLabel } from "@/components/ui/kbd";
import { createContext, memo, useContext, useDeferredValue, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Popover } from "@base-ui/react/popover";
import katex from "katex";
import { ExternalLink, ListIcon, SearchIcon } from "lucide-react";
import "katex/dist/katex.min.css";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { tokenizeInline, type InlineToken } from "@/lib/inline-md";
import { countWords, type Chapter } from "@/lib/book-md";
import { outline, parseBlocks, type Block } from "@/lib/md-blocks";
import { chapterTexts, findActive, findInTexts, matchRanges } from "@/lib/find";
import { domainOf, kindOfUrl } from "@/lib/kinds";
import { cn, plural } from "@/lib/utils";

// A compiled book, read in the app: its contents, one chapter at a time, and
// the small Markdown renderer behind both. Shared by a finished compilation and
// the home page's examples.

// The whole compilation, readable right here, to check it before it goes to an
// e-reader or an AI. One chapter at a time: the heaviest book (every source at
// its cap) is tens of thousands of words, and one chapter renders instantly
// where the whole book would not. Open on the left pane; the
// downloads sit in the compilation pane.
export function BookReader({
  chapters,
  at,
  onGo,
  find = "",
  findJump = 0,
}: {
  chapters: Chapter[];
  at: number;
  onGo: (i: number) => void;
  // What BookFind looks for, marked in the chapter; each new `findJump` (a
  // result picked) also brings its first match into view.
  find?: string;
  findJump?: number;
}) {
  const topRef = useRef<HTMLDivElement>(null);
  // The chapter's text only, not its title or source link: what BookFind
  // counted is what gets marked.
  const bodyRef = useRef<HTMLDivElement>(null);
  // Deferred while typing; cleared at once (WebKit took a second to let go).
  const deferredFind = useDeferredValue(find);
  const marked = find.trim() ? deferredFind : "";
  // Every chapter change (the contents in the side pane, or Previous/Next)
  // brings the reader back to the chapter's top. Not on arrival.
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    topRef.current?.scrollIntoView({ block: "start" });
  }, [at]);
  const chapter = chapters.length ? chapters[Math.min(at, chapters.length - 1)] : undefined;
  // After the scroll to the chapter's top above, so a picked result wins.
  const jumped = useRef(findJump);
  useEffect(() => {
    const ranges = bodyRef.current ? findRanges(bodyRef.current, marked) : [];
    const highlights = typeof CSS !== "undefined" ? CSS.highlights : undefined;
    if (highlights) {
      if (ranges.length) highlights.set("find", new Highlight(...ranges));
      else highlights.delete("find");
    }
    if (findJump === jumped.current) return;
    // Spent even when nothing on the page matched (a word split by bold), so
    // it can't fire later on a chapter turn.
    jumped.current = findJump;
    const target = ranges[0]?.startContainer.parentElement;
    const body = bodyRef.current;
    if (!target || !body) return;
    // The chapter's lazy figures load after this and push the match down: keep
    // it centred while they arrive, until the reader scrolls on their own.
    const center = () => target.scrollIntoView({ block: "center", behavior: "instant" });
    center();
    const settle = new ResizeObserver(center);
    // The wrapper is display: contents, with no box of its own to observe.
    settle.observe(body.parentElement ?? body);
    const stop = () => {
      settle.disconnect();
      clearTimeout(timer);
      for (const e of USER_SCROLL) window.removeEventListener(e, stop, true);
    };
    const timer = setTimeout(stop, 2000);
    for (const e of USER_SCROLL) window.addEventListener(e, stop, { capture: true, passive: true });
    return stop;
  }, [chapter, marked, findJump]);
  useEffect(() => () => void (typeof CSS !== "undefined" && CSS.highlights?.delete("find")), []);
  if (!chapter) return null;
  // Bottom room (pb-16) so Previous / Next never sit on the window's edge
  // once scrolled to the end: a scroll box drops its own bottom padding.
  return (
    // scroll-mt clears the app header and, on a phone, the bar under it.
    <div ref={topRef} className="flex scroll-mt-28 flex-col gap-6 pb-16">
        <span className="text-muted-foreground text-xs tabular-nums">
          Chapter {at + 1} of {chapters.length}
        </span>
        <article className="flex max-w-prose flex-col gap-4 wrap-break-word">
          <h2 className="font-display text-3xl tracking-tight text-balance">
            {chapter.title}
          </h2>
          {chapter.source && (
            <a
              href={chapter.source}
              target="_blank"
              rel="noreferrer"
              className="text-muted-foreground hover:text-foreground -mt-2 inline-flex w-fit items-center gap-1 text-xs transition-colors"
            >
              {originalLabel(chapter.source)}
              <ExternalLink className="size-3" />
            </a>
          )}
          {/* Its words are not verbatim: said here as the files say it. */}
          {chapter.edited && (
            <p className="text-muted-foreground -mt-2 text-xs">Edited from speech</p>
          )}
          <div ref={bodyRef} className="contents">
            <MarkdownPreview md={chapter.body} reading />
          </div>
        </article>
        {chapters.length > 1 && (
          <div className="flex justify-between gap-2">
            <Button type="button" variant="outline" disabled={at === 0} onClick={() => onGo(at - 1)}>
              <Kbd><KeyLabel k="←" /></Kbd>
              Previous
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={at >= chapters.length - 1}
              onClick={() => onGo(at + 1)}
            >
              Next
              <Kbd><KeyLabel k="→" /></Kbd>
            </Button>
          </div>
        )}
    </div>
  );
}

// An audio chapter's source is its file, on a host that names nobody (see
// domainOf): the link says what it opens instead.
function originalLabel(url: string): string {
  const domain = domainOf(kindOfUrl(url), url);
  return domain ? `Open original on ${domain}` : "Open original audio";
}

// The book's contents in the side pane, next to the downloads: every chapter
// with its length, the one open in the reader marked. Picking one opens it.
export function BookContents({
  chapters,
  at,
  onGo,
  className,
  title = true,
}: {
  chapters: Chapter[];
  at: number;
  onGo: (i: number) => void;
  className?: string;
  // False where the list already sits under a heading of its own (the sheet).
  title?: boolean;
}) {
  if (chapters.length < 2) return null;
  return (
    <nav aria-label="Contents" className={cn("flex flex-col gap-2", className)}>
      {title && <h3 className="eyebrow">Contents</h3>}
      <ol className="-mx-2 flex flex-col">
        {chapters.map((c, i) => (
          <li key={i} className="line-in" style={{ "--i": i } as React.CSSProperties}>
            <button
              type="button"
              onClick={() => onGo(i)}
              aria-current={i === at ? "true" : undefined}
              className={cn(
                "hover:bg-muted/50 focus-visible:ring-ring flex w-full items-baseline gap-3 rounded-md px-2 py-1.5 text-left text-sm transition-colors focus-visible:ring-2 focus-visible:outline-none",
                i === at ? "text-foreground font-medium" : "text-muted-foreground",
              )}
            >
              <span className="text-muted-foreground w-5 shrink-0 text-xs tabular-nums">
                {i + 1}
              </span>
              <span className="line-clamp-2 min-w-0 flex-1">{c.title}</span>
              <span className="text-muted-foreground shrink-0 text-xs tabular-nums">
                {countWords(c.body).toLocaleString("en-US")}
              </span>
            </button>
          </li>
        ))}
      </ol>
    </nav>
  );
}

const USER_SCROLL = ["wheel", "touchstart", "keydown", "pointerdown"] as const;

// Ranges over the matches in the rendered chapter, text node by text node: a
// match split by markup (half in bold) is left unmarked, which find tolerates.
// Note numbers and KaTeX's hidden MathML are the page's, not the text BookFind
// counted, so they are passed over (data-find-skip).
function findRanges(root: HTMLElement, query: string): Range[] {
  if (!query.trim()) return [];
  const ranges: Range[] = [];
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode: (node) =>
      node.parentElement?.closest("[data-find-skip], .katex-mathml")
        ? NodeFilter.FILTER_REJECT
        : NodeFilter.FILTER_ACCEPT,
  });
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    for (const [start, end] of matchRanges(node.textContent ?? "", query)) {
      const range = document.createRange();
      range.setStart(node, start);
      range.setEnd(node, end);
      ranges.push(range);
    }
  }
  return ranges;
}

// "Find in book", in the side pane: the reader shows one chapter at a time,
// so the browser's own find never sees the others. While it holds a query its
// results take the place of the contents; picking one opens that chapter at
// its first match.
export function BookFind({
  chapters,
  at,
  query,
  onQuery,
  onPick,
  className,
}: {
  chapters: Chapter[];
  at: number;
  query: string;
  onQuery: (q: string) => void;
  onPick: (i: number) => void;
  className?: string;
}) {
  // Read and folded on the first real query, not on opening the book: most
  // readers never search, and the biggest books take a moment to prepare.
  const texts = useMemo(() => {
    let cache: ReturnType<typeof chapterTexts> | undefined;
    return () => (cache ??= chapterTexts(chapters));
  }, [chapters]);
  const deferred = useDeferredValue(query);
  const searching = findActive(deferred);
  const hits = useMemo(() => (searching ? findInTexts(texts(), deferred) : []), [texts, deferred, searching]);
  const total = hits.reduce((n, h) => n + h.count, 0);
  return (
    <div className={cn("flex flex-col gap-3", className)}>
      <div className="relative">
        <SearchIcon
          aria-hidden
          className="text-muted-foreground pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2"
        />
        <Input
          type="search"
          value={query}
          onChange={(e) => onQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Escape" && query) {
              e.stopPropagation();
              onQuery("");
            }
          }}
          placeholder="Find in book"
          aria-label="Find in book"
          className="pl-9"
        />
      </div>
      {/* Mounted empty before any search, so screen readers announce the
          count as it changes rather than missing a region born with text. */}
      <p role="status" className={cn("text-muted-foreground text-xs", !searching && "sr-only")}>
        {searching
          ? total
            ? `${total} ${total === 1 ? "match" : "matches"} in ${plural(hits.length, "chapter")}`
            : "No matches."
          : ""}
      </p>
      {searching && (
        <nav aria-label="Find results" className="flex flex-col gap-2">
          <ol className="-mx-2 flex flex-col">
            {hits.map((h) => (
              <li key={h.chapter}>
                <button
                  type="button"
                  onClick={() => onPick(h.chapter)}
                  aria-current={h.chapter === at ? "true" : undefined}
                  className="hover:bg-muted/50 focus-visible:ring-ring flex w-full flex-col gap-0.5 rounded-md px-2 py-1.5 text-left text-sm transition-colors focus-visible:ring-2 focus-visible:outline-none"
                >
                  <span className="flex items-baseline gap-3">
                    <span className={cn("line-clamp-1 min-w-0 flex-1", h.chapter === at && "font-medium")}>
                      {chapters[h.chapter].title}
                    </span>
                    <span className="text-muted-foreground shrink-0 text-xs tabular-nums">{h.count}</span>
                  </span>
                  <span className="text-muted-foreground line-clamp-2 text-xs">{h.snippet}</span>
                </button>
              </li>
            ))}
          </ol>
        </nav>
      )}
    </div>
  );
}

// A long chapter's main sections in the side pane, under the contents: a
// single Wikipedia article is a one-chapter book of ten thousand words, and
// the contents alone list nothing to jump to. Picking one scrolls the reader
// to its heading (MarkdownPreview gives them their ids). Left out under three
// sections, where the chapter is short enough to scroll.
export function ChapterSections({
  chapter,
  className,
  title = true,
  onPick = jumpTo,
}: {
  chapter?: Chapter;
  className?: string;
  // False where the list already sits under a heading of its own (the sheet).
  title?: boolean;
  // The sheet closes first, then jumps (MobileBookBar).
  onPick?: (heading: HTMLElement | null) => void;
}) {
  const sections = useChapterSections(chapter);
  if (!sections.length) return null;
  return (
    <nav aria-label="Sections" className={cn("flex flex-col gap-2", className)}>
      {title && <h3 className="eyebrow">Sections</h3>}
      <ol className="-mx-2 flex flex-col">
        {sections.map((s) => (
          <li key={s.index}>
            <button
              type="button"
              onClick={() => onPick(document.getElementById(sectionId(s.index)))}
              className="text-muted-foreground hover:bg-muted/50 hover:text-foreground focus-visible:ring-ring flex w-full rounded-md px-2 py-1.5 text-left text-sm transition-colors focus-visible:ring-2 focus-visible:outline-none"
            >
              <span className="line-clamp-2 min-w-0">{s.text}</span>
            </button>
          </li>
        ))}
      </ol>
    </nav>
  );
}

const sectionId = (index: number) => `section-${index}`;

function useChapterSections(chapter?: Chapter) {
  return useMemo(() => {
    const sections = chapter ? outline(parseBlocks(chapter.body)) : [];
    return sections.length < 3 ? [] : sections;
  }, [chapter]);
}

// Instant, not the page's smooth scroll: on a phone the window scrolls, and a
// long glide passes lazy figures that load and move the heading away from
// where it was headed (seen in WebKit).
function jumpTo(heading: HTMLElement | null) {
  heading?.scrollIntoView({ block: "start", behavior: "instant" });
  // Reading, and the next Tab, carry on from the section itself.
  heading?.focus({ preventScroll: true });
}

// On a phone the compilation pane sits under the whole reader, so its contents
// and its way out are a chapter's length (tens of thousands of pixels, in a
// big book) away. This bar stays pinned under the app header instead: the
// contents open in a sheet, and `action` is the pane's quiet way out. Not on
// a wide screen, where the pane sits beside the reader.
export function MobileBookBar({
  chapters,
  at,
  onGo,
  action,
  find,
}: {
  chapters: Chapter[];
  at: number;
  onGo: (i: number) => void;
  action?: ReactNode;
  // Find in book, as beside the reader on a wide screen; a book of one
  // chapter has the browser's own find.
  find?: { query: string; onQuery: (q: string) => void; onPick: (i: number) => void };
}) {
  const [open, setOpen] = useState(false);
  // What was picked in the sheet, acted on as it closes: a section takes the
  // focus, a found chapter opens at its match once the page can scroll again.
  const picked = useRef<HTMLElement | null>(null);
  const foundAt = useRef<number | null>(null);
  const many = chapters.length > 1;
  const sections = useChapterSections(chapters[at]).length > 0;
  if (!many && !sections && !action) return null;
  return (
    // Bleeds to the column's edges (its padding is p-6 / sm:p-8), and its blur
    // matches the app header's.
    <div className="bg-card/95 supports-[backdrop-filter]:bg-card/80 sticky top-header z-10 -mx-6 -mt-6 flex items-center justify-between gap-3 border-b px-6 py-2 backdrop-blur sm:-mx-8 sm:-mt-8 sm:px-8 lg:hidden">
      {many || sections ? (
        <Sheet open={open} onOpenChange={setOpen}>
          <SheetTrigger
            render={
              <Button type="button" variant="ghost" size="sm" className="text-foreground -ml-2.5" />
            }
          >
            <ListIcon />
            {many ? "Contents" : "Sections"}
            {many && (
              <span className="text-muted-foreground tabular-nums">
                {Math.min(at, chapters.length - 1) + 1} of {chapters.length}
              </span>
            )}
          </SheetTrigger>
          <SheetContent
            side="bottom"
            className="max-h-[80svh] gap-0"
            finalFocus={() => {
              const heading = picked.current;
              const found = foundAt.current;
              picked.current = null;
              foundAt.current = null;
              if (found !== null) find?.onPick(found);
              if (!heading) return true;
              jumpTo(heading);
              return heading;
            }}
          >
            <SheetHeader className="px-6 pt-5 pb-3">
              <SheetTitle className="eyebrow">{many ? "Contents" : "Sections"}</SheetTitle>
            </SheetHeader>
            <div className="flex flex-col gap-6 overflow-y-auto px-4 pb-[max(1.5rem,env(safe-area-inset-bottom))]">
              {find && many && (
                <BookFind
                  chapters={chapters}
                  at={at}
                  query={find.query}
                  onQuery={find.onQuery}
                  onPick={(i) => {
                    foundAt.current = i;
                    setOpen(false);
                  }}
                />
              )}
              {!(find && many && findActive(find.query)) && (
                <>
                  <BookContents
                    chapters={chapters}
                    at={at}
                    title={false}
                    onGo={(i) => {
                      onGo(i);
                      setOpen(false);
                    }}
                  />
                  <ChapterSections
                    chapter={chapters[at]}
                    title={many}
                    onPick={(heading) => {
                      picked.current = heading;
                      setOpen(false);
                    }}
                  />
                </>
              )}
            </div>
          </SheetContent>
        </Sheet>
      ) : (
        <span />
      )}
      {action}
    </div>
  );
}

// A deliberately small Markdown renderer for the subset the compiler writes
// (lib/md-blocks: headings, fenced code, quotes, nested lists, tables, figures;
// lib/inline-md: emphasis, links, code, sup/sub, math, footnote calls). It reads "$10 and $20"
// as prices the way Pandoc does, which a stock Markdown library would not.
// `reading`: the chapter in the reader, set for long reading (ink, 16px, open
// leading). Without it, a compact muted excerpt (the review preview).
// Memoised: a whole chapter is tens of thousands of words, and the reader
// around it re-renders on every key typed in Find in book.
export const MarkdownPreview = memo(function MarkdownPreview({
  md,
  reading = false,
}: {
  md: string;
  reading?: boolean;
}) {
  const all = parseBlocks(md);
  const notes = collectNotes(md, all);
  const flow = all.filter((b) => b.t !== "note");
  // Each top-level heading's anchor, numbered as outline() numbers them.
  const anchors = new Map<Block, string>(
    reading ? flow.filter((b) => b.t === "heading").map((b, i) => [b, sectionId(i)]) : [],
  );
  return (
    <Notes.Provider value={notes}>
    <div
      className={cn(
        "flex flex-col",
        reading
          ? "text-foreground gap-4 text-base leading-relaxed"
          : "text-muted-foreground gap-2 text-sm leading-relaxed",
      )}
    >
      {groupFigures(flow).map((block, i) =>
        Array.isArray(block) ? (
          // Figures in a row at the source (a gallery, an article's run of
          // examples) sit side by side, not stacked as a strip of thumbnails.
          <div key={i} className="grid grid-cols-1 items-start gap-x-4 gap-y-5 sm:grid-cols-2">
            {block.map((f, j) => (
              <figure key={j} className="flex flex-col gap-2">
                <FigureImage src={f.src} className="h-auto w-full" />
                {f.caption && <FigureCaption text={f.caption} />}
              </figure>
            ))}
          </div>
        ) : (
          renderBlock(block, i, reading, anchors.get(block))
        ),
      )}
      {reading && notes.size > 0 && <NoteList notes={notes} />}
    </div>
    </Notes.Provider>
  );
});

// A chapter's footnotes by label, numbered in the order the text calls them.
type Note = { n: number; blocks: Block[] };
const Notes = createContext<Map<string, Note>>(new Map());

function collectNotes(md: string, blocks: Block[]): Map<string, Note> {
  const bodies = new Map<string, Block[]>();
  for (const b of blocks) if (b.t === "note") bodies.set(b.label, b.blocks);
  const notes = new Map<string, Note>();
  for (const m of md.matchAll(/\[\^([^\]\s]+)\](?!:)/g)) {
    const body = bodies.get(m[1]);
    if (body && !notes.has(m[1])) notes.set(m[1], { n: notes.size + 1, blocks: body });
  }
  return notes;
}

// The call: its number, opening the note beside the text (an e-reader's
// popup), so reading never jumps to the chapter's end.
function NoteRef({ label }: { label: string }) {
  const note = useContext(Notes).get(label);
  if (!note) return null;
  return (
    <Popover.Root>
      <Popover.Trigger
        aria-label={`Note ${note.n}`}
        data-find-skip=""
        className="text-link focus-visible:ring-ring relative -my-1 rounded-sm after:absolute after:-inset-x-2 after:-inset-y-3 after:content-[''] px-px align-super text-[0.7em] leading-none tabular-nums focus-visible:ring-2 focus-visible:outline-none"
      >
        {note.n}
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Positioner side="top" sideOffset={6} collisionPadding={16} className="z-50">
          <Popover.Popup
            className={cn(
              "bg-popover text-popover-foreground ring-foreground/10 flex max-h-72 w-[min(24rem,calc(100vw-2rem))] flex-col gap-2 overflow-y-auto rounded-md px-4 py-3 text-sm leading-relaxed shadow-lg ring-1",
              "origin-(--transform-origin) transition-[opacity,scale] duration-150 ease-out-quint data-[ending-style]:scale-97 data-[ending-style]:opacity-0 data-[starting-style]:scale-97 data-[starting-style]:opacity-0 motion-reduce:transition-opacity",
            )}
          >
            {note.blocks.map((b, i) => renderBlock(b, i, false))}
          </Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  );
}

// Every note again at the chapter's end, as a printed book sets them.
function NoteList({ notes }: { notes: Map<string, Note> }) {
  return (
    <section aria-label="Notes" className="border-foreground/10 mt-6 flex flex-col gap-3 border-t pt-6">
      <h3 className="eyebrow">Notes</h3>
      <ol className="text-muted-foreground flex flex-col gap-2 text-sm leading-relaxed">
        {[...notes.values()].map((note) => (
          <li key={note.n} className="flex gap-3">
            <span data-find-skip="" className="w-6 shrink-0 text-right tabular-nums">
              {note.n}
            </span>
            <div className="flex min-w-0 flex-col gap-2">{note.blocks.map((b, i) => renderBlock(b, i, false))}</div>
          </li>
        ))}
      </ol>
    </section>
  );
}

type FigureBlock = Extract<Block, { t: "figure" }>;

// Runs of two or more figures become one group; everything else passes through.
function groupFigures(blocks: Block[]): (Block | FigureBlock[])[] {
  const out: (Block | FigureBlock[])[] = [];
  let run: FigureBlock[] = [];
  const flush = () => {
    if (run.length > 1) out.push(run);
    else out.push(...run);
    run = [];
  };
  for (const b of blocks) {
    if (b.t === "figure") run.push(b);
    else {
      flush();
      out.push(b);
    }
  }
  flush();
  return out;
}

// A faint rim: a photo shot on white would otherwise sit on the dark page
// like a sticker.
function FigureImage({ src, className }: { src: string; className?: string }) {
  return (
    // eslint-disable-next-line @next/next/no-img-element -- remote figures from the source, shown as-is
    <img
      src={src}
      alt=""
      loading="lazy"
      className={cn("ring-foreground/10 rounded-sm ring-1", className)}
    />
  );
}

// Set under its image, as wide as it and no wider, in the page's own muted
// voice: links stay links but drop the underline that made every name shout.
function FigureCaption({ text }: { text: string }) {
  return (
    <figcaption className="text-muted-foreground [contain:inline-size] text-sm leading-snug [&_a]:no-underline [&_a:hover]:underline">
      {renderInline(text)}
    </figcaption>
  );
}

function renderBlock(block: Block, key: number, reading: boolean, id?: string): React.ReactNode {
  switch (block.t) {
    case "heading":
      return (
        // scroll-mt as the chapter top's: clear of the header and the phone bar.
        <p
          key={key}
          id={id}
          tabIndex={id ? -1 : undefined}
          className={cn("text-foreground scroll-mt-28 font-semibold outline-none", reading ? "mt-4" : "mt-1")}
        >
          {renderInline(block.text)}
        </p>
      );
    case "paragraph":
      return <p key={key}>{renderInline(block.text)}</p>;
    case "code":
      return (
        <pre key={key} className="bg-muted overflow-x-auto rounded-sm px-3 py-2 font-mono text-[0.8em] leading-snug">
          <code>{block.text}</code>
        </pre>
      );
    case "quote":
      return (
        <blockquote key={key} className="border-foreground/20 text-muted-foreground flex flex-col gap-2 border-l-2 pl-4">
          {block.blocks.map((b, i) => renderBlock(b, i, reading))}
        </blockquote>
      );
    case "list": {
      const List = block.ordered ? "ol" : "ul";
      return (
        <List key={key} className={cn("flex flex-col gap-1 pl-5", block.ordered ? "list-decimal" : "list-disc")}>
          {block.items.map((item, j) => (
            <li key={j}>
              {renderInline(item.text)}
              {item.blocks.length > 0 && (
                <div className="mt-1 flex flex-col gap-2">{item.blocks.map((b, i) => renderBlock(b, i, reading))}</div>
              )}
            </li>
          ))}
        </List>
      );
    }
    case "figure": {
      const img = <FigureImage src={block.src} className="max-h-96 max-w-full object-contain" />;
      // w-fit plus the caption's inline-size containment: the caption wraps at
      // the image's width instead of stretching the figure past it. A floor
      // under that width: a lazy image not loaded yet is 0 wide, and its
      // caption would stack one letter per line until it arrives.
      return block.caption ? (
        <figure key={key} className="flex w-fit max-w-full min-w-[min(16rem,100%)] flex-col gap-2 self-center">
          {img}
          <FigureCaption text={block.caption} />
        </figure>
      ) : (
        <div key={key} className="self-center">{img}</div>
      );
    }
    case "note":
      return null; // set apart by MarkdownPreview
    case "table":
      // An all-blank header (a table with no <th> row at the source) is left out.
      // Rules drawn from the ink, not the UI's near-invisible --border: a firm
      // one under the header, faint ones between rows. The outer cells drop
      // their side padding so the table lines up with the text around it.
      return (
        <div key={key} className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-sm">
            {block.head.some(Boolean) && (
              <thead>
                <tr>
                  {block.head.map((cell, j) => (
                    <th key={j} className="border-foreground/30 text-foreground border-b px-3 pb-2 align-bottom font-semibold first:pl-0 last:pr-0">
                      {renderInline(cell)}
                    </th>
                  ))}
                </tr>
              </thead>
            )}
            <tbody>
              {block.rows.map((row, r) => (
                <tr key={r} className="border-foreground/10 border-b last:border-0">
                  {row.map((cell, j) => (
                    <td key={j} className="px-3 py-2.5 align-top first:pl-0 last:pr-0">
                      {renderInline(cell)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
  }
}

function renderInline(text: string): React.ReactNode[] {
  return tokenizeInline(text).map(renderToken);
}

function renderToken(token: InlineToken, key: number): React.ReactNode {
  switch (token.t) {
    case "text":
      return token.text;
    case "strong":
      return <strong key={key}>{renderInline(token.text)}</strong>;
    case "em":
      return <em key={key}>{token.children.map(renderToken)}</em>;
    case "link":
      return (
        <a
          key={key}
          href={token.href}
          target="_blank"
          rel="noreferrer"
          className="text-link"
        >
          {renderInline(token.text)}
        </a>
      );
    case "math":
      // KaTeX writes the TeX the compiler kept from the source; with its
      // defaults (no \href, no raw HTML) the markup it returns is safe.
      return (
        <span
          key={key}
          // A long inline formula (a matrix, a sentence in \text) can't wrap
          // and would widen the whole page on a phone: it scrolls in its own
          // box instead. Short ones stay inline, on the text's baseline.
          className={cn(
            token.display
              ? "block max-w-full overflow-x-auto py-1"
              : token.tex.length > 40 && "inline-block max-w-full overflow-x-auto overflow-y-hidden py-0.5 align-middle",
          )}
          dangerouslySetInnerHTML={{
            __html: katex.renderToString(token.tex, { displayMode: token.display, throwOnError: false }),
          }}
        />
      );
    case "noteref":
      return <NoteRef key={key} label={token.label} />;
    case "sup":
      return <sup key={key}>{token.children.map(renderToken)}</sup>;
    case "sub":
      return <sub key={key}>{token.children.map(renderToken)}</sub>;
    case "code":
      return (
        <code key={key} className="bg-muted rounded px-1 text-[0.85em]">
          {token.text}
        </code>
      );
  }
}
