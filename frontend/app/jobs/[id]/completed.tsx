import { useEffect, useMemo, useState, type CSSProperties } from "react";
import Link from "next/link";
import { PlusIcon } from "lucide-react";

import { Kbd } from "@/components/ui/kbd";
import { useShortcut } from "@/lib/shortcuts";
import { buttonVariants } from "@/components/ui/button";
import { BookActions, CopyMarkdownButton, DownloadPdfButton } from "@/components/book-actions";
import { Notice } from "@/components/ui/notice";
import { Logomark } from "@/components/brand";
import { CompilationPane, WorkPane } from "@/components/compilation-pane";
import { clearDraft } from "@/lib/workspace-draft";
import { cn, plural } from "@/lib/utils";
import { BookContents, BookFind, BookReader, ChapterSections, MobileBookBar } from "@/components/book";
import { countWords, splitBook } from "@/lib/book-md";
import { findActive } from "@/lib/find";
import { getDownloadUrl, type DiscoveredItem, type JobResponse } from "@/lib/api";
import { isLeftOutState, itemTitle, TOKENS_PER_WORD } from "@/lib/review";
import { StatusMessage } from "./shared";

// Which items count as "in the compilation": items that actually became
// chapters take precedence, so a source whose every item was left out is never
// counted or named as if it made the book. Falls back to the raw selection
// (jobs from before per-item outcomes carry none) and then to the full list.
function builtChapterItems(items: DiscoveredItem[]): DiscoveredItem[] {
  const selected = items.filter((it) => it.selected);
  const built = selected.filter((it) => it.compile_state === "done");
  return built.length ? built : selected.length ? selected : items;
}

// The payoff screen, framed as three destinations for the same compilation: EPUB
// to read on an e-reader, PDF for an e-ink tablet, Markdown to feed an AI. The Markdown twin is fetched
// once so we can offer instant Copy and show its size (the AI's context budget
// is what the user weighs). We never gate by size: the right limit depends on
// the target LLM, so we inform rather than hide.
export function CompletedView({ jobId, job }: { jobId: string; job: JobResponse }) {
  const [md, setMd] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    fetch(getDownloadUrl(jobId, "md"))
      .then((r) => (r.ok ? r.text() : Promise.reject(new Error("fetch failed"))))
      .then((t) => {
        if (!cancelled) setMd(t);
      })
      .catch(() => {
        /* leave Copy disabled; Download still works */
      });
    return () => {
      cancelled = true;
    };
  }, [jobId]);
  const epubBytes = job.epub_bytes ?? null;
  const pdfBytes = job.pdf_bytes ?? null;
  const chapters = useMemo(() => (md ? splitBook(md) : []), [md]);
  const [at, setAt] = useState(0);
  const [find, setFind] = useState("");
  const [findJump, setFindJump] = useState(0);
  const pickFound = (i: number) => {
    setAt(i);
    setFindJump((n) => n + 1);
  };
  const words = md ? countWords(md) : null;
  const tokens = words != null ? Math.round(words * TOKENS_PER_WORD) : null;

  // Sources actually represented in the compilation: a source whose every item
  // was left out isn't in the book, and counting it would overstate what the
  // user is holding.
  const counted = builtChapterItems(job.discovered_items);
  const sourceCount =
    new Set(counted.map((it) => it.source_index)).size || job.sources.length;

  // Arriving here plays a one-shot arrival: the outputs cascade in. The rAF
  // defers the flip one frame so the transition runs from the hidden start
  // rather than being painted already-shown; reduced motion renders the settled
  // state instantly.
  const [revealed, setRevealed] = useState(false);
  useEffect(() => {
    const id = requestAnimationFrame(() => setRevealed(true));
    return () => cancelAnimationFrame(id);
  }, []);
  const rise =
    "transition-[opacity,transform] duration-1000 ease-out-expo motion-reduce:transition-none";
  const riseIn = revealed ? "translate-y-0 opacity-100" : "translate-y-2 opacity-0";
  const delay = (ms: number) => ({
    transitionDelay: revealed ? `${ms}ms` : "0ms",
  });

  // D downloads the EPUB, C copies the Markdown, ← → turn the chapters.
  useShortcut("d", () => {
    const a = document.createElement("a");
    a.href = getDownloadUrl(jobId);
    a.download = "";
    a.click();
  });
  useShortcut("arrowleft", () => setAt((i) => Math.max(0, i - 1)), chapters.length > 1);
  useShortcut("arrowright", () => setAt((i) => Math.min(chapters.length - 1, i + 1)), chapters.length > 1);

  const shownWords = useCountUp(words);
  const meta = `${plural(sourceCount, "source")}${
    shownWords != null ? ` · ~${shownWords.toLocaleString("en-US")} words` : ""
  }`;

  // Starting over is the quietest move, so it sits in the pane's header, out
  // of the row of things to do with this book (N does it from anywhere). On a
  // phone the pane is a whole chapter down the page, so the bar over the
  // reader carries it instead.
  const newCompilation = (
    <Link
      href="/"
      onClick={clearDraft}
      className={cn(
        buttonVariants({ variant: "ghost", size: "sm" }),
        "text-muted-foreground -my-1.5 -mr-2.5",
      )}
    >
      <PlusIcon />
      New
      <Kbd>N</Kbd>
    </Link>
  );

  return (
    <>
      {/* The book itself, open on the left: the thing just made, to check
          before it goes to an e-reader or an AI. */}
      <WorkPane label="Your compilation">
        {md && (
          <MobileBookBar
            chapters={chapters}
            at={at}
            onGo={setAt}
            action={newCompilation}
            find={{ query: find, onQuery: setFind, onPick: pickFound }}
          />
        )}
        {md ? (
          <BookReader chapters={chapters} at={at} onGo={setAt} find={find} findJump={findJump} />
        ) : (
          <StatusMessage label="Opening the compilation…" />
        )}
      </WorkPane>

      <CompilationPane
        eyebrow={
          <>
            <Logomark className="h-3.5 w-auto" />
            Ready
          </>
        }
        title={job.book_title ?? ""}
        action={<span className="max-lg:hidden">{newCompilation}</span>}
        titleClassName="ink-in"
        meta={meta}
        // What you do with the book, pinned under its contents so a long
        // table never pushes the downloads off screen. Download (the EPUB) is
        // the one gold action, the PDF and the copy for an AI sit under it;
        // what each format is for is said once, in the line under them.
        footer={
          <div className={cn("flex flex-col gap-2", rise, riseIn)} style={delay(350)}>
            <div className="flex flex-col gap-2">
              <BookActions
                epubUrl={getDownloadUrl(jobId)}
                pdfUrl={pdfBytes != null ? getDownloadUrl(jobId, "pdf") : undefined}
                mdUrl={getDownloadUrl(jobId, "md")}
                title={job.book_title ?? ""}
                epubNote={
                  epubBytes != null
                    ? `For your e-reader · ${formatBytes(epubBytes)}`
                    : "For your e-reader"
                }
                pdfNote={
                  pdfBytes != null ? `For an e-ink tablet · ${formatBytes(pdfBytes)}` : undefined
                }
                mdNote={
                  tokens != null ? `For your AI · ~${formatTokens(tokens)} tokens` : "For your AI"
                }
              />
              <div className="grid auto-cols-fr grid-flow-col gap-2">
                {pdfBytes != null && <DownloadPdfButton url={getDownloadUrl(jobId, "pdf")} />}
                <CopyMarkdownButton md={md} shortcut tip="Copy the Markdown, to paste into your AI" />
              </div>
            </div>
            <p className="text-muted-foreground text-xs">
              EPUB for e-readers{pdfBytes != null && " · PDF for e-ink tablets"} · Markdown for AI
            </p>
            {tokens != null && tokens > 200000 && (
              <p className="text-muted-foreground text-xs">
                Large for some AIs: attaching the Markdown file may work better than pasting it.
              </p>
            )}
          </div>
        }
      >
        {md && chapters.length > 1 && (
          <BookFind
            chapters={chapters}
            at={at}
            query={find}
            onQuery={setFind}
            onPick={pickFound}
            className="max-lg:hidden"
          />
        )}
        {!findActive(find) && (
          <>
            <BookContents chapters={chapters} at={at} onGo={setAt} className="max-lg:hidden" />
            <ChapterSections chapter={chapters[at]} className="max-lg:hidden" />
          </>
        )}

        <LeftOutNotice
          items={job.discovered_items}
          className={cn(rise, riseIn)}
          style={delay(500)}
        />
      </CompilationPane>
    </>
  );
}

// A number that runs up to its value once, when it first arrives (the finished
// book's word count), easing out like the rest of the arrival.
function useCountUp(target: number | null, ms = 1200): number | null {
  const [shown, setShown] = useState<number | null>(null);
  useEffect(() => {
    if (target == null) return;
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) {
      setShown(target);
      return;
    }
    const start = performance.now();
    let frame = requestAnimationFrame(function tick(now) {
      const t = Math.min((now - start) / ms, 1);
      setShown(Math.round(target * (1 - (1 - t) ** 4)));
      if (t < 1) frame = requestAnimationFrame(tick);
    });
    return () => cancelAnimationFrame(frame);
  }, [target, ms]);
  return shown;
}

// What the user picked and didn't get. It sits above the downloads, not below:
// context for what they're about to take away, not a footnote. Absent entirely
// when everything made it, so a clean run never wears a warning. The arrival
// props (`className`/`style`) go on a wrapper INSIDE this component, past the
// early return: the pane is a flex column with a `gap`, so a caller-side
// wrapper would leave a gap-sized blank slot on a clean run.
function LeftOutNotice({
  items,
  className,
  style,
}: {
  items: DiscoveredItem[];
  className?: string;
  style?: CSSProperties;
}) {
  const leftOut = items.filter((it) => isLeftOutState(it.compile_state));
  if (leftOut.length === 0) return null;
  return (
    <div className={className} style={style}>
      <Notice variant="warning">
        <span className="font-medium">
          {plural(leftOut.length, "chapter")} didn’t make it in
        </span>
        {/* Bounded rather than truncated: a long list scrolls, so a compilation
            that lost twenty items says so twenty times instead of hiding the tail
            behind a count. */}
        <ul className="mt-1.5 flex max-h-40 flex-col gap-1.5 overflow-y-auto">
          {leftOut.map((it) => (
            <li key={it.id} className="flex min-w-0 flex-col">
              <span className="truncate" title={itemTitle(it)}>{itemTitle(it)}</span>
              {it.compile_note && <span className="text-xs">{it.compile_note}</span>}
            </li>
          ))}
        </ul>
      </Notice>
    </div>
  );
}

function formatBytes(n: number): string {
  if (n < 1024 * 1024) return `${Math.max(1, Math.round(n / 1024))} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

function formatTokens(n: number): string {
  return n >= 1000 ? `${Math.round(n / 1000)}k` : `${n}`;
}
