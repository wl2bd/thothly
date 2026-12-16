"use client";

import { EnterKey, Kbd, ModKey } from "@/components/ui/kbd";
import { useShortcut } from "@/lib/shortcuts";
import {
  addTransitionType,
  startTransition,
  useDeferredValue,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { toast } from "sonner";

import {
  HistoryIcon,
  PlusIcon,
  PodcastIcon,
  SearchIcon,
  SearchXIcon,
  XIcon,
} from "lucide-react";

import { Notice } from "@/components/ui/notice";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Tooltip } from "@/components/ui/tooltip";
import { highlightMatch } from "@/components/highlight";
import { CompilationHistory } from "@/components/compilation-history";
import { ProviderIcon } from "@/components/provider-icon";
import { ToolSketch } from "@/components/tool-sketch";
import { CompilationPane, PANE_TOGGLE, WorkPane } from "@/components/compilation-pane";
import {
  createJob,
  MAX_SOURCES,
  searchStream,
  type SearchResult,
} from "@/lib/api";
import {
  getHistoryServerSnapshot,
  forgetCompilation,
  getHistorySnapshot,
  recordCompilation,
  subscribeHistory,
} from "@/lib/history";
import {
  loadDraft,
  normalizeUrl,
  saveDraft,
  saveJobDraft,
  stagedFromResult,
  stagedFromUrl,
  toSourceSpec,
  type Draft,
  type StagedSource,
} from "@/lib/workspace-draft";
import { Skeleton } from "skullet/react";
import { EXAMPLES, examplePath, type ExampleSlug } from "@/lib/examples";
import { reusableJob, type FromJob } from "@/lib/job-reuse";
import { cn, plural } from "@/lib/utils";
import { useScrollFade } from "@/lib/use-scroll-fade";
import { mergeBatch } from "@/lib/search-merge";
import {
  MetaSep,
  SourceMedia,
  SourceTypePill,
  CollectionNote,
  MEDIUM_ORDER,
  mediumLabel,
} from "@/components/source-kind";
import { domainOf, kindFromResultType } from "@/lib/kinds";

// Every settled query is a paid search (ScrapeCreators + triage), so a
// half-typed word must not go out. A space ends a word, so it searches at once;
// mid-word, wait for a real pause (at 400 ms, "Desig" and typos were searched
// and billed). Results take seconds to arrive, so the wait barely shows. The
// backend caches exact repeats for five minutes.
const SEARCH_DEBOUNCE_MS = 900;

// The staging machine: search on the left, the compilation it builds on the
// right. Picking a result puts it in the compilation, which stays on screen
// while the search goes on — the two used to take turns inside one card.
export function Compose({ initialQuery }: { initialQuery?: string }) {
  // The server has no sessionStorage, so the workspace renders empty there and
  // remounts once on the client with the tab's saved list (browser Back, or
  // "← Sources" from a compilation, find their sources again).
  const onClient = useSyncExternalStore(noSubscribe, () => true, () => false);
  return (
    <ComposeWorkspace
      key={onClient ? "client" : "server"}
      initialQuery={initialQuery}
      initialDraft={onClient ? loadDraft() : null}
      persist={onClient}
    />
  );
}

const noSubscribe = () => () => {};

function ComposeWorkspace({
  initialQuery,
  initialDraft,
  persist,
}: {
  initialQuery?: string;
  initialDraft: Draft | null;
  persist: boolean;
}) {
  const router = useRouter();
  // Held so the clear (×) button and Escape can wipe the bar and hand focus
  // straight back, keeping the search → pick → clear → re-search loop on the
  // keyboard without a detour to the mouse.
  const inputRef = useRef<HTMLInputElement>(null);
  // Ready to type on arrival, where there is a keyboard: on a touch screen,
  // focus would throw the keyboard over the page.
  useEffect(() => {
    if (matchMedia("(pointer: fine)").matches) inputRef.current?.focus();
  }, []);
  // True only between a pointer press on a result and its toggle. Lets a click
  // pick hand focus back to the search bar (keeping search → pick → search
  // fluid) WITHOUT stealing it from a keyboard user tabbing the checkboxes.
  const pickedByPointer = useRef(false);
  // Set once the user reaches for the results (pointer over the list, a scroll,
  // a touch, focus): from then on late batches append instead of interleaving,
  // so a row never moves under the pointer. Reset by each new query.
  const resultsFrozen = useRef(false);

  // Seeded from ?q=…, so an old /app?q= link arrives with its search running.
  const [query, setQuery] = useState(initialQuery ?? "");
  const [results, setResults] = useState<SearchResult[]>([]);
  // The providers that failed this search, to say which results are missing.
  const [failedProviders, setFailedProviders] = useState<string[]>([])
  const [searching, setSearching] = useState(false);
  // The query the current `results` belong to — lets the list distinguish a
  // search that hasn't run yet from one that settled empty (see the effect).
  const [settledQuery, setSettledQuery] = useState("");
  // Which content type to show ("all" = no filter), and how to order them
  // ("relevance" = the backend's cross-provider ranking). Filtering is by TYPE
  // (Video / Episode / Article), not by provider, so it stays generalist as new
  // platforms are added. Both reset on every new search so stale controls never
  // blank out or mis-order the next query.
  const [typeFilter, setTypeFilter] = useState<string>("all");
  const [sortBy, setSortBy] = useState<string>("relevance");

  const [staged, setStaged] = useState<StagedSource[]>(initialDraft?.staged ?? []);
  // The compilation's name. Suggested from the search that brought in its
  // first source, until the user types their own; a pasted link suggests
  // nothing, so the title never freezes on a URL.
  const [suggestedTitle, setSuggestedTitle] = useState(initialDraft?.suggestedTitle ?? "");
  const [typedTitle, setTypedTitle] = useState<string | null>(initialDraft?.typedTitle ?? null);
  const title = typedTitle ?? suggestedTitle;
  const [queries, setQueries] = useState<string[]>(initialDraft?.queries ?? []);
  // The compilation this list came back from, reopened by Review when nothing
  // changed (see reusableJob). Forgotten as soon as a new compilation starts.
  const [fromJob, setFromJob] = useState<FromJob | undefined>(initialDraft?.fromJob);
  // No pane until there is something to put in it: a staged source, or a
  // compilation this browser remembers. The search takes the full width.
  const history = useSyncExternalStore(subscribeHistory, getHistorySnapshot, getHistoryServerSnapshot);
  const showPane = staged.length > 0 || (history?.length ?? 0) > 0;

  // Kept for the tab's session, so going back finds the list again. Only the
  // client-side mount writes: the hydration pass starts empty and must not
  // wipe what the remount is about to read.
  useEffect(() => {
    if (persist) saveDraft({ staged, suggestedTitle, typedTitle, queries, fromJob });
  }, [persist, staged, suggestedTitle, typedTitle, queries, fromJob]);
  const [submitting, setSubmitting] = useState(false);
  // Two error slots, one per pane: a failed search is said where the search
  // is, a failed Review where the Review button is.
  const [error, setError] = useState<string | null>(null);
  const [compileError, setCompileError] = useState<string | null>(null);

  const trimmed = query.trim();
  const queryIsUrl = looksLikeUrl(trimmed);
  // The results panel is gated on a DEFERRED query, so the heavy re-render
  // rides a transition while the input stays on the live `query`. No view
  // transition may start from it (see CompilationPane's morphOn): one would
  // freeze the page mid-word and drop the letters typed meanwhile.
  const deferredTrimmed = useDeferredValue(query).trim();

  // The query actually searched: follows `trimmed` at once when a word ends (a
  // trailing space), the bar is cleared or a link is pasted, and after
  // SEARCH_DEBOUNCE_MS otherwise. Typing the space after an already-searched
  // word sets the same string, so it never searches twice.
  const [searchTerm, setSearchTerm] = useState(trimmed);
  const wordDone = /\s$/.test(query);
  useEffect(() => {
    const now = trimmed === "" || queryIsUrl || wordDone;
    const timer = setTimeout(() => setSearchTerm(trimmed), now ? 0 : SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [trimmed, queryIsUrl, wordDone]);

  // Multi-provider search of `searchTerm`. A pasted link never triggers a search
  // (it's added directly on Enter); only free text does. A new term aborts
  // the in-flight request so only the latest query's results land. All state
  // updates happen inside the deferred callback (never synchronously in the
  // effect body) so a fast typer doesn't cause cascading re-renders.
  //
  // `settledQuery` records which query the current results belong to. Until a
  // search settles for the live query it stays out of sync, which is how the
  // list tells "search pending" (show the skeleton) apart from "search returned
  // nothing" (show the empty state) — otherwise the gap between the keystroke
  // and the debounced request flashes "No results" before the search even runs.
  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    const term = searchTerm;
    const isReset = term === "" || looksLikeUrl(term);

    // The query's first answer: its results replace the last query's, with the
    // filter and sort back to their defaults.
    const settle = (rows: SearchResult[], failed: string[]) => {
      resultsFrozen.current = false;
      setResults(mergeBatch([], rows, true));
      setFailedProviders(failed);
      setTypeFilter("all");
      setSortBy("relevance");
      setSettledQuery(term);
    };

    const timer = setTimeout(async () => {
      // A failure belongs to the search that hit it: a new search (the demo's
      // backend awake again) or a cleared field takes its message away.
      setError(null);
      if (isReset) {
        // Clearing the bar folds the card back to its pristine state through the
        // same flow-card transition as every other phase change.
        startTransition(() => {
          settle([], []);
          setSearching(false);
        });
        return;
      }
      // The pending skeleton stays immediate (instant feedback to a keystroke);
      // only the settles below are transitions.
      setSearching(true);
      // Providers answer one by one (podcasts in under a second, YouTube and
      // the web in a few): the first batch replaces the previous query's rows,
      // later ones interleave by relevance until the user reaches for the list,
      // then append (see `mergeBatch`).
      let first = true;
      try {
        await searchStream(
          term,
          (batch) => {
            if (cancelled) return;
            const isFirst = first;
            first = false;
            // Settle inside a transition so a batch never blocks typing. It
            // starts no view transition: batches land while the user is still
            // typing, and a view transition would swallow their keystrokes.
            startTransition(() => {
              const failed = batch.error ? [batch.provider] : [];
              if (isFirst) {
                settle(batch.results, failed);
              } else {
                const frozen = resultsFrozen.current;
                setResults((prev) => mergeBatch(prev, batch.results, frozen));
                setFailedProviders((prev) => [...prev, ...failed]);
              }
            });
          },
          controller.signal,
        );
        if (cancelled) return;
        startTransition(() => {
          // A stream that ended without a single batch still settles the query.
          if (first) settle([], []);
          setSearching(false);
        });
      } catch (err) {
        if (cancelled || (err as Error).name === "AbortError") return;
        setError(err instanceof Error ? err.message : String(err));
        startTransition(() => {
          if (first) settle([], []);
          else setSettledQuery(term);
          setSearching(false);
        });
      }
    }, 0);

    return () => {
      cancelled = true;
      controller.abort();
      clearTimeout(timer);
    };
  }, [searchTerm]);

  // Checking a result stages it straight into the Sources list (unchecking
  // removes it) — there's no separate "add" step. The checkbox reads its state
  // from `staged`, so the results list, the Sources recap and the count always
  // agree, and a selection survives moving from one search to the next.
  // The first source opens the pane (or swaps the history for the list) and the
  // last one closes it: those updates run in a transition so the flow-card
  // ViewTransition animates them like every other phase change. Within a
  // non-empty list the rows animate themselves (StagedRow).
  function paneChange(changes: boolean, update: () => void) {
    if (!changes) return update();
    startTransition(() => {
      addTransitionType(PANE_TOGGLE);
      update();
    });
  }

  function toggleResultStaged(r: SearchResult) {
    const unstaging = staged.some((s) => s.url === r.url);
    paneChange(staged.length === 0 || (unstaging && staged.length === 1), () =>
      updateStaged(r),
    );
    // Click picks return to the bar so the next query types straight away;
    // keyboard picks keep their place in the list (see pickedByPointer).
    // Mouse only, and without scrolling: on a touch screen it would jump the
    // page back to the top and open the keyboard at every tap.
    if (pickedByPointer.current && matchMedia("(pointer: fine)").matches)
      inputRef.current?.focus({ preventScroll: true });
    pickedByPointer.current = false;
  }

  function updateStaged(r: SearchResult) {
    // An empty list is a new compilation: the old name goes, even one restored
    // from an earlier compilation or typed, and this search names the new one.
    if (staged.length === 0) {
      setSuggestedTitle(sentenceCase(trimmed));
      setTypedTitle(null);
      setFromJob(undefined);
    }
    if (trimmed !== "" && !staged.some((s) => s.url === r.url))
      setQueries((prev) => [trimmed, ...prev.filter((q) => q !== trimmed)].slice(0, 5));
    setStaged((prev) =>
      prev.some((s) => s.url === r.url)
        ? prev.filter((s) => s.url !== r.url)
        : prev.length >= MAX_SOURCES
          ? prev
          : [...prev, stagedFromResult(r, !queryIsUrl && trimmed !== "" ? trimmed : undefined)],
    );
  }

  function stageSources(toAdd: StagedSource[]) {
    setStaged((prev) => {
      const seen = new Set(prev.map((s) => s.url));
      const merged = [...prev];
      for (const s of toAdd) {
        if (!seen.has(s.url)) {
          merged.push(s);
          seen.add(s.url);
        }
      }
      return merged.slice(0, MAX_SOURCES);
    });
  }

  // Enter on a pasted link adds it straight to the sources (the paste-a-URL
  // flow). On a search term it searches now, skipping the debounce: pressing
  // Enter and seeing nothing for a second read as a dead field. Proceeding
  // stays a deliberate click (Review), never this keystroke.
  function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (!queryIsUrl) {
      if (trimmed !== "") setSearchTerm(trimmed);
      return;
    }
    if (staged.length >= MAX_SOURCES) {
      setError(SOURCES_FULL);
      return;
    }
    const url = normalizeUrl(trimmed);
    // A link names nothing, so a new compilation starts unnamed.
    if (staged.length === 0) {
      setSuggestedTitle("");
      setTypedTitle(null);
      setFromJob(undefined);
    }
    paneChange(staged.length === 0, () => stageSources([stagedFromUrl(url)]));
    setQuery("");
  }

  // Removing is instant and undoable: the toast puts the source back where it
  // was, so a slip of the finger costs nothing.
  function removeStaged(url: string) {
    const index = staged.findIndex((s) => s.url === url);
    if (index === -1) return;
    const removed = staged[index];
    paneChange(staged.length === 1, () =>
      setStaged((prev) => prev.filter((s) => s.url !== url)),
    );
    toast("Source removed", {
      description: removed.title,
      action: {
        label: "Undo",
        onClick: () =>
          setStaged((prev) =>
            prev.some((s) => s.url === url) || prev.length >= MAX_SOURCES
              ? prev
              : [...prev.slice(0, index), removed, ...prev.slice(index)],
          ),
      },
    });
  }

  // Wipe the whole staged compilation — the "start over with entirely different
  // sources" escape hatch beside Review. Undoable like a single removal: it is
  // the bigger loss of the two.
  function resetStaged() {
    const before = { staged, suggestedTitle, typedTitle, queries, fromJob };
    paneChange(true, () => {
      setStaged([]);
      setSuggestedTitle("");
      setTypedTitle(null);
      setQueries([]);
      setFromJob(undefined);
    });
    toast("Sources cleared", {
      description: plural(before.staged.length, "source"),
      action: {
        label: "Undo",
        onClick: () =>
          paneChange(true, () => {
            setStaged(before.staged);
            setSuggestedTitle(before.suggestedTitle);
            setTypedTitle(before.typedTitle);
            setQueries(before.queries);
            setFromJob(before.fromJob);
          }),
      },
    });
  }

  // Empty the bar and hand focus back — the shared "start a fresh search"
  // gesture behind the clear (x), Escape, and the "New search" button.
  function clearQuery() {
    setQuery("");
    inputRef.current?.focus();
  }

  async function onCompile() {
    if (staged.length === 0) return;
    // Back from a review with nothing changed: that review is still there.
    const fromStatus = history?.find((e) => e.id === fromJob?.id)?.status;
    const reopen = reusableJob(fromJob, staged.map((s) => s.url), title, fromStatus);
    if (reopen) {
      router.push(`/jobs/${reopen}`);
      return;
    }
    setSubmitting(true);
    setCompileError(null);
    try {
      const job = await createJob(staged.map(toSourceSpec), title.trim());
      // The review this one replaces was never compiled: it would only sit in
      // the history as a second To review.
      if (fromJob && fromStatus === "reviewing") forgetCompilation(fromJob.id);
      // Remembered before the navigation, so a compile that is still running
      // when the tab is closed is already in this browser's list to come back
      // to. The response carries everything the snapshot needs.
      recordCompilation(job);
      saveJobDraft(job.id, { staged, suggestedTitle, typedTitle });
      router.push(`/jobs/${job.id}`);
    } catch (err) {
      setCompileError(err instanceof Error ? err.message : String(err));
      setSubmitting(false);
    }
  }

  const showResults = !looksLikeUrl(deferredTrimmed) && deferredTrimmed !== "";
  // True once a search has actually run for the live query. Before that the list
  // shows a skeleton, not the empty state, so "No results" can never precede the
  // loading indicator for a query whose search is still pending.
  const settled = settledQuery === trimmed;
  const filteredResults =
    typeFilter === "all"
      ? results
      : results.filter((r) => kindFromResultType(r.type, r.url).medium === typeFilter);
  const visibleResults = sortResults(filteredResults, sortBy);
  // Checkbox state for each result is read from the staged list (by URL), so the
  // results, the compilation and the count never drift apart.
  const stagedUrls = new Set(staged.map((s) => s.url));
  const full = staged.length >= MAX_SOURCES;
  // Bumped by a click on a row the full compilation can't take: the count,
  // which says why, flashes once in answer.
  const [blockedTick, setBlockedTick] = useState(0);
  // No row for the live query yet: the debounce hasn't fired, or providers are
  // still out (a batch can land empty, say no podcast for this query, while the
  // others run), so "No results" only shows once every provider has answered.
  // Skullet measures real rows built from sample results, so the skeleton has the
  // exact geometry of what lands.
  const pendingFirst = (!settled || searching) && results.length === 0;
  const reviewLabel = submitting
    ? "Starting…"
    : staged.length > 0
      ? `Review ${plural(staged.length, "source")}`
      : "Review sources";

  // "/" to the search, like most sites with one; Mod+Enter runs the pane's
  // primary action, even from the title field.
  useShortcut("/", () => inputRef.current?.focus());
  useShortcut("mod+enter", () => void onCompile(), staged.length > 0 && !submitting);

  // The search block (catchline, field, results) jumps to its new place in
  // one frame, then glides there from where it was: only a transform moves,
  // so the glide stays smooth while results render and batches land below.
  // Animating the layout itself (spacers, row heights) re-laid the whole
  // column every frame and stuttered.
  const liftRef = useRef<HTMLDivElement>(null);
  // Measured on the field, not the block: at rest the catchline tops the
  // block, so the block's own top barely moves while the field rises.
  const fieldRef = useRef<HTMLFormElement>(null);
  const liftTop = useRef<number | null>(null);
  const liftGlide = useRef<Animation | null>(null);
  useLayoutEffect(() => {
    const el = liftRef.current;
    const field = fieldRef.current;
    if (!el || !field) return;
    const from = liftTop.current;
    liftGlide.current?.cancel();
    const to = field.getBoundingClientRect().top;
    if (from === null || Math.abs(from - to) < 1) return;
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    liftGlide.current = el.animate(
      [{ transform: `translateY(${from - to}px)` }, { transform: "none" }],
      { duration: 500, easing: "cubic-bezier(0.22, 1, 0.36, 1)" },
    );
  }, [showResults]);
  // Where the block sits on screen after every commit (mid-glide included),
  // so the next glide starts from what the user actually sees.
  useLayoutEffect(() => {
    liftTop.current = fieldRef.current?.getBoundingClientRect().top ?? null;
  });

  // A suggestion chip runs its search. The chips sit far down the page, and
  // the page below the field collapses into results, so the scroll position
  // is brought back to the field or the search (and its alerts) land off
  // screen. The field's measured top is renewed so the glide that follows
  // starts from where the field now is. Focus only where a keyboard exists:
  // on a touch screen it would open the on-screen keyboard over the results.
  function runSuggestion(q: string) {
    window.scrollTo(0, 0);
    liftTop.current = fieldRef.current?.getBoundingClientRect().top ?? null;
    setQuery(q);
    setSearchTerm(q);
    if (matchMedia("(pointer: fine)").matches) inputRef.current?.focus({ preventScroll: true });
  }

  // The layout's glow is in full colour only here, at rest; a search (or
  // leaving the page) lets it ease down to its light trace.
  useEffect(() => {
    const html = document.documentElement;
    html.toggleAttribute("data-glow-full", !showResults);
    return () => html.removeAttribute("data-glow-full");
  }, [showResults]);

  return (
    <>
      <WorkPane
        label="Search"
        transitionName="search-column"
        // Phone, no search: hug the field so the compilation sits right
        // under it.
        className={cn(!showResults && "max-lg:flex-none")}
      >
          {/* Wide screens at rest: two growing spacers centre the whole block
              in the pane; a search shrinks them to nothing, sliding the field
              up to where the results need it. */}
          <div
            aria-hidden="true"
            className={cn(
              "hidden lg:block",
              // Half the bottom spacer's share: the block sits a little high,
              // so the sketch comes up into the first screen.
              showResults ? "grow-0" : "grow",
            )}
          />
          <div ref={liftRef} className="relative flex flex-col gap-6">
          {/* The catchline, only while the page is at rest. A search lifts it
              out of the flow, above the field, where it fades as it rides up
              with the block. */}
          <div
            className={cn(
              "transition-opacity duration-500 ease-out-quint",
              showResults
                ? "pointer-events-none absolute inset-x-0 bottom-full opacity-0"
                : "opacity-100",
            )}
            aria-hidden={showResults}
          >
            <div>
              <div className="flex flex-col items-center gap-3 pt-2 pb-8 text-center">
                {/* Said plainly while the product is being built. */}
                <Badge variant="outline" className="text-muted-foreground mb-1 font-normal">
                  Early preview
                </Badge>
                {/* Title and subtitle read as one group. */}
                <div className="flex flex-col items-center gap-2">
                  <h1 className="font-display text-display leading-display tracking-tight text-balance">
                    Make anything readable
                  </h1>
                  <p className="text-muted-foreground max-w-2xl text-xl text-balance">
                    Turn videos, podcasts and articles into one publication, typeset for your e-reader.
                  </p>
                </div>
              </div>
            </div>
          </div>
          <form ref={fieldRef} onSubmit={onSubmit} className="flex flex-col gap-2">
            {/* A plain field, the magnifier always in place. */}
            <div className="relative">
              <SearchIcon
                aria-hidden="true"
                className="text-muted-foreground pointer-events-none absolute top-1/2 left-4 size-5 -translate-y-1/2"
              />
              <Input
                ref={inputRef}
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => {
                  // Escape wipes the bar (and only then) so a held query can be
                  // cleared without reaching for the × or select-all-delete.
                  if (e.key === "Escape" && query !== "") {
                    e.preventDefault();
                    clearQuery();
                  }
                }}
                placeholder="Type a topic or paste a link…"
                size="lg"
                // The page's first stop after the title: a step lighter than
                // the ground, a firmer edge, a placeholder that reads.
                className={cn(
                  "bg-card border-input pl-12",
                  // Right: room for the in-field Add (pasted link) or the
                  // clear × (search term), nothing when empty.
                  queryIsUrl ? "pr-36" : query !== "" ? "pr-24" : "pr-12",
                )}
                autoComplete="off"
              />
              {/* Trailing in-field control. A pasted link gets its own Add
                  action right where it was typed (Enter mirrors it); a search
                  term gets the clear ×; an empty bar gets neither. */}
              {queryIsUrl ? (
                <Button
                  type="submit"
                  disabled={submitting}
                  aria-label="Add to sources"
                  // An inset, not -translate-y-1/2: Button's press affordance
                  // writes the same translate and would drop the pill.
                  className="absolute top-2 right-2"
                >
                  <PlusIcon />
                  Add
                  <Kbd><EnterKey /></Kbd>
                </Button>
              ) : query === "" ? (
                // An empty bar says how to reach it from anywhere on the page.
                <Kbd className="text-muted-foreground pointer-events-none absolute top-1/2 right-4 -translate-y-1/2">
                  /
                </Kbd>
              ) : (
                query !== "" && (
                  // Esc does what the × does, so it is written beside it.
                  <div className="absolute top-3 right-3 flex items-center gap-1">
                    <Kbd className="text-muted-foreground pointer-events-none">Esc</Kbd>
                    <Button
                      type="button"
                      variant="nav"
                      size="icon-sm"
                      onClick={clearQuery}
                      aria-label="Clear search"
                      aria-keyshortcuts="Escape"
                    >
                      <XIcon className="size-4" />
                    </Button>
                  </div>
                )
              )}
            </div>
          </form>

          {/* Once sources are in: the searches that brought them, to go back
              to one, instead of a pane gone blank. */}
          {deferredTrimmed === "" && staged.length > 0 && queries.length > 0 && (
            <div className="flex flex-col items-center gap-3 pt-6">
              <span className="eyebrow">Search again</span>
              <div className="flex flex-wrap justify-center gap-2">
                {queries.map((q) => (
                  <Button
                    key={q}
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => runSuggestion(q)}
                  >
                    <HistoryIcon />
                    {q}
                  </Button>
                ))}
              </div>
            </div>
          )}

          {/* First visit: something to press instead of a blank pane. A real
              search, so it shows the tool at work, and never a dead link. */}
          {/* On the deferred query, like the results: it leaves in the same
              frame as they arrive, so the field never jumps twice. */}
          {deferredTrimmed === "" && staged.length === 0 && (
            // Bottom padding here, not only on the pane: content that
            // overflows the pane's box scrolls past the pane's own padding.
            <div className="flex flex-col items-center gap-3 lg:pb-8">
              {/* What a search gives, drawn in reading order: the sources it
                  finds, threaded down into one book. Not on a phone: three
                  columns don't fit, and the compilation belongs right under
                  the field there. */}
              <div className="hidden w-full pt-8 sm:block">
                <ToolSketch />
              </div>
              {/* The two uses, each with topics to try: an ebook to read, or
                  context for an AI. Their rows line up across the columns
                  (subgrid), whatever wraps. */}
              <div className="grid w-full gap-8 pt-4 text-left sm:grid-cols-2">
                {USES.map((use) => (
                  <section key={use.eyebrow} className="row-span-5 grid grid-rows-subgrid gap-2">
                    {/* Muted, as a label: on the glow's darkest point it
                        reaches 4.2:1, under AA for its size. A deliberate
                        exception (Wael, 2026-10-22) so the title leads. */}
                    <span className="eyebrow">{use.eyebrow}</span>
                    <h2 className="font-display text-xl tracking-tight">{use.title}</h2>
                    {/* What goes in, or where it goes: the four most used,
                        in their own colours, fading out to say there are
                        more. */}
                    <span
                      role="img"
                      aria-label={use.marksLabel}
                      className="text-foreground flex items-center gap-2.5 justify-self-start [mask-image:linear-gradient(to_right,#000_40%,transparent)] pr-4 [&_svg]:size-4"
                    >
                      {use.marks}
                    </span>
                    <div className="flex flex-wrap gap-2 pt-2">
                      {use.topics.map((q) => (
                        // Suggestions, not buttons: no fill, a faint edge,
                        // quieter ink than the search field above.
                        <Button
                          key={q}
                          type="button"
                          variant="outline"
                          size="sm"
                          className="border-input text-foreground bg-transparent shadow-none"
                          onClick={() => runSuggestion(q)}
                        >
                          {q}
                        </Button>
                      ))}
                    </div>
                    {/* Real ones, made by the app, to see what you'd get: what
                        went in is the point, so each says it. */}
                    {/* Muted like the eyebrow, the same exception. */}
                    <ul className="text-muted-foreground flex flex-col gap-1 pt-1 text-sm">
                      {use.examples.map((slug) => (
                        <li key={slug}>
                          Example:{" "}
                          <Link href={examplePath(slug)} className="text-link hover:text-foreground">
                            {EXAMPLES[slug].title}
                          </Link>
                          , from {EXAMPLES[slug].from}
                        </li>
                      ))}
                    </ul>
                  </section>
                ))}
              </div>
            </div>
          )}

          {/* The limit is said only while it still holds: removing a source
              lifts it. */}
          {error && !(error === SOURCES_FULL && !full) && <Notice variant="error">{error}</Notice>}

          {/* Full: why the remaining results can't be added, at the top like
              every alert (the count in the pane says it too). */}
          {showResults && full && error !== SOURCES_FULL && (
            <Notice variant="limit">{SOURCES_FULL}</Notice>
          )}

          {/* Phone, while a search runs: the pane that carries this error on a
              desktop is hidden, so it opens the results instead. */}
          {showResults && staged.length > 0 && compileError && (
            <Notice variant="error" className="lg:hidden">{compileError}</Notice>
          )}

          {/* A provider that failed is said above the list, like every other
              alert in the app (the review screen keeps its states on the rows
              and nothing at the bottom), so alerts are always looked for in
              one place. */}
          {showResults &&
            failedProviders.length > 0 &&
            (() => {
              // Concrete, distinct names — "web search", not "the web" (too
              // broad when YouTube/podcast results are still shown). The raw
              // provider codes are lowercase: "web", "youtube", "podcast".
              const labels: Record<string, string> = {
                web: "web search",
                youtube: "YouTube",
                podcast: "podcasts",
              };
              const names = failedProviders.map((p) => labels[p] ?? p);
              const list =
                names.length > 1
                  ? `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`
                  : names[0];
              const subject = list.charAt(0).toUpperCase() + list.slice(1);
              // Build the whole sentence as one string so there's never a glued
              // "web"+"didn't" from JSX collapsing the space between nodes.
              return (
                <Notice variant="warning">
                  {`${subject} didn't respond. ${results.length > 0 ? "Showing the other results." : "Try again in a moment."}`}
                </Notice>
              );
            })()}


          {/* Chips and Sort share a row where there is room for one. On a phone
              the chips scroll sideways and Sort stacks under them. */}
          {/* Drawn in the skeleton too (from the sample results), so the row
              is already in place when the first results land and the list
              below never gets pushed down. */}
          {showResults && (results.length > 0 || pendingFirst) && (
            <Skeleton
              loading={pendingFirst}
              className={pendingFirst ? "skeleton-quiet" : undefined}
            >
              <div className="flex flex-col items-start gap-2 sm:flex-row sm:items-center sm:justify-between">
                <TypeFilter
                  results={pendingFirst ? SAMPLE_RESULTS : results}
                  active={typeFilter}
                  onChange={(v) => startTransition(() => setTypeFilter(v))}
                />
                <SortSelect
                  value={sortBy}
                  onChange={(v) => startTransition(() => setSortBy(v))}
                />
              </div>
            </Skeleton>
          )}

          {showResults && (
            <SearchResults
              searching={searching}
              settled={settled}
              pendingFirst={pendingFirst}
              query={trimmed}
              results={visibleResults}
              stagedUrls={stagedUrls}
              full={full}
              onToggle={toggleResultStaged}
              onBlocked={() => setBlockedTick((t) => t + 1)}
              onPointerPick={() => (pickedByPointer.current = true)}
              onEngage={() => (resultsFrozen.current = true)}
              failed={error !== null && error !== SOURCES_FULL}
            />
          )}

          </div>

          <div
            aria-hidden="true"
            className={cn(
              "hidden lg:block",
              showResults ? "grow-0" : "grow-2",
            )}
          />
      </WorkPane>

      {/* The compilation. On a phone it gives way to the search while one
          runs, and a compact bar (below) keeps Review within thumb's reach. */}
      {showPane && (
        <CompilationPane
          // The compilation being built, named from its first source; before
          // that there is nothing to name, and its body is the history.
          eyebrow="New compilation"
          title={staged.length > 0 ? title : "No sources yet"}
          titleClassName={staged.length > 0 ? undefined : "text-muted-foreground"}
          onTitleChange={staged.length > 0 ? setTypedTitle : undefined}
          meta={<SourceCount count={staged.length} tick={blockedTick} />}
          className={cn(showResults && "max-lg:hidden")}
          // Search runs transitions on every keystroke and every result
          // batch; only the pane opening or closing morphs the card.
          morphOn={[PANE_TOGGLE]}
          notice={compileError && <Notice variant="error">{compileError}</Notice>}
          footer={
            <>
              <div className="flex gap-2">
                {staged.length > 0 && (
                  <Button
                    type="button"
                    variant="ghost"
                    onClick={resetStaged}
                    disabled={submitting}
                    className="text-muted-foreground"
                  >
                    Clear all
                  </Button>
                )}
                <Button
                  onClick={onCompile}
                  disabled={submitting || staged.length === 0}
                  aria-keyshortcuts="Control+Enter Meta+Enter"
                  className="flex-1"
                >
                  {reviewLabel}
                  {staged.length > 0 && !submitting && (
                    <Kbd>
                      <ModKey /> <EnterKey />
                    </Kbd>
                  )}
                </Button>
              </div>
            </>
          }
        >
          {staged.length === 0 ? (
            <CompilationHistory />
          ) : (
            <>
              <ul className="flex flex-col gap-2">
                {staged.map((s) => (
                  <StagedRow
                    key={s.url}
                    source={s}
                    onRemove={() => removeStaged(s.url)}
                  />
                ))}
              </ul>
              {/* A playlist of 200 videos is one of the five: said once, in
                  words, since the row's own note only explains on hover. */}
              {staged.some((s) => s.type.collection) && (
                <p className="text-muted-foreground text-xs leading-relaxed">
                  A playlist, channel or site counts as one source. It opens
                  into its chapters at review, where you pick the ones you want.
                </p>
              )}
              {/* The compilations already made stay one click away while a
                  new one is built, so one still compiling can be found again. */}
              {(history?.length ?? 0) > 0 && <EarlierCompilations count={history!.length} />}
            </>
          )}
        </CompilationPane>
      )}

      {/* Phone only, while a search runs: the compilation shrinks to its count
          and its action, pinned at the bottom of the screen. */}
      {showResults && staged.length > 0 && (
        <div className="bg-background/95 supports-[backdrop-filter]:bg-background/80 sticky bottom-0 flex flex-col gap-3 border-t px-4 py-3 backdrop-blur lg:hidden">
          <div className="flex items-center justify-between gap-3">
            <span className="text-muted-foreground text-sm">
              <SourceCount count={staged.length} tick={blockedTick} />
            </span>
            <Button onClick={onCompile} disabled={submitting}>
              {reviewLabel}
            </Button>
          </div>
        </div>
      )}
    </>
  );
}

// The history, folded under the sources being staged: a quiet toggle, the
// full list once opened.
function EarlierCompilations({ count }: { count: number }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="flex flex-col gap-4 border-t pt-4">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="text-muted-foreground hover:text-foreground text-link w-fit text-sm"
      >
        {open ? "Hide your compilations" : `Your compilations (${count})`}
      </button>
      {open && <CompilationHistory />}
    </div>
  );
}

// One source in the compilation pane. The pane is 400px wide, so the row is the
// search row's compact cousin: smaller media, one meta line.
function StagedRow({
  source: s,
  onRemove,
}: {
  source: StagedSource;
  onRemove: () => void;
}) {
  const kind = s.type;
  const origin = s.author ?? domainOf(kind, s.url);
  return (
    // Slides in from the search side when picked, so the eye follows the
    // result into the compilation. @starting-style: no JS, no library.
    <li className="bg-card shadow-surface flex items-center gap-3 rounded-lg border px-3 py-3 transition-[opacity,translate] duration-300 ease-out-quint motion-reduce:transition-none starting:-translate-x-3 starting:opacity-0">
      <SourceMedia
        kind={kind}
        url={s.url}
        thumbnail={s.thumbnail}
        duration={formatDuration(s.durationS)}
        className="h-9 w-14"
      />
      <span className="flex min-w-0 flex-1 flex-col gap-1">
        <span className="line-clamp-2 text-sm leading-snug" title={s.title}>{s.title}</span>
        <span className="text-muted-foreground flex min-w-0 items-center gap-1.5 overflow-hidden text-xs">
          <SourceTypePill kind={kind} className="shrink-0" />
          {origin && (
            <>
              <MetaSep />
              <span className="min-w-0 truncate">{origin}</span>
            </>
          )}
          {kind.collection && <CollectionNote />}
        </span>
      </span>
      <Tooltip content="Remove source">
        <Button
          type="button"
          variant="nav"
          size="icon-sm"
          onClick={onRemove}
          aria-label="Remove source"
        >
          <XIcon />
        </Button>
      </Tooltip>
    </li>
  );
}

interface SearchResultsProps {
  searching: boolean;
  // Whether a search has actually settled for the live query. Until it has, the
  // list shows the skeleton rather than the empty state.
  settled: boolean;
  // Nothing on screen yet for this query (see Compose): the skeleton shows.
  pendingFirst: boolean;
  query: string;
  results: SearchResult[];
  stagedUrls: Set<string>;
  // The compilation holds MAX_SOURCES already: unpicked rows can't be checked.
  full: boolean;
  onToggle: (result: SearchResult) => void;
  // A click on a row the full compilation can't take.
  onBlocked: () => void;
  // Fired on a pointer press of a row, so the parent can tell a click pick from
  // a keyboard pick and only return focus to the bar for the former.
  onPointerPick: () => void;
  // The user reached for the list: its order must stop changing.
  onEngage: () => void;
  // The search itself failed (the server didn't answer): the alert above says
  // so, and "no results" would send the visitor to the wrong fix. One source
  // failing is different: the others' empty answer is still true.
  failed: boolean;
}

function SearchResults({
  searching,
  settled,
  pendingFirst,
  query,
  results,
  stagedUrls,
  full,
  onToggle,
  onBlocked,
  onPointerPick,
  onEngage,
  failed,
}: SearchResultsProps) {
  // The list scrolls inside the card between the filter row and the sources
  // footer, so it fades on both edges that hide content — the same softening as
  // every other scroll area, so rows dissolve at the seams instead of cutting on
  // a hard line. Re-measured when the result count changes.
  const listRef = useRef<HTMLUListElement>(null);
  const fade = useScrollFade(listRef, {}, [
    results.length,
  ]);


  // Settled and empty: a centered, deliberate state (not a stray line). The
  // query is echoed back and the next move is spelled out, including the
  // paste-a-link path that always works.
  if (!pendingFirst && results.length === 0) {
    if (failed) return null;
    return (
      <div className="text-muted-foreground flex flex-col items-center gap-3 px-6 py-10 text-center">
        <SearchXIcon
          className="size-6"
          aria-hidden="true"
        />
        <div className="flex flex-col gap-1">
          <p className="text-foreground text-sm font-medium">
            No results for “{query}”
          </p>
          <p className="text-xs leading-relaxed text-balance">
            Try different words, or paste a link to add it directly.
          </p>
        </div>
      </div>
    );
  }

  const rowProps = { query, stagedUrls, full, onToggle, onBlocked, onPointerPick };

  // While a new query is in flight the old rows stay put but dim, so the list
  // reads as "updating" instead of flickering empty. Rows of the live query
  // stay at full strength while its slower providers come in, announced by a
  // short skeleton at the bottom.
  return (
    <Skeleton
      loading={pendingFirst}
      label="Searching"
      className="-mx-2 flex flex-1 flex-col"
    >
      <ul
        ref={listRef}
        style={fade}
        aria-busy={searching || undefined}
        onPointerEnter={onEngage}
        onTouchStart={onEngage}
        onWheel={onEngage}
        onScroll={onEngage}
        onFocus={onEngage}
        className={cn(
          "flex min-h-0 flex-1 flex-col gap-1 transition-opacity",
          pendingFirst ? "overflow-hidden" : "overflow-y-auto",
          !settled && !pendingFirst && "opacity-60",
        )}
      >
        {(pendingFirst ? SAMPLE_RESULTS : results).map((r) => (
          <ResultRow key={r.id} result={r} {...rowProps} />
        ))}
        {settled && searching && !pendingFirst && (
          <li>
            <Skeleton loading label="Searching more sources">
              <ul className="flex flex-col gap-1">
                {SAMPLE_RESULTS.slice(0, 2).map((r) => (
                  <ResultRow key={r.id} result={r} {...rowProps} />
                ))}
              </ul>
            </Skeleton>
          </li>
        )}
      </ul>
    </Skeleton>
  );
}

// Stand-ins the skeleton is measured from: never shown as text, only as the
// shape of real rows. Mixed kinds and title lengths so the bars vary like a
// real list. Enough rows to reach the bottom of a tall screen; the list clips
// the rest.
const SAMPLE_RESULTS: SearchResult[] = [
  ["video", "youtube", "A complete introduction to the subject, from first principles", 2840],
  ["episode", "podcast", "Episode 112: a long conversation about where the field is going next", 4210],
  ["web", "web", "The essential guide, explained", null],
  ["video", "youtube", "Lecture 4: the core ideas and why they matter today", 3550],
  ["web", "web", "What most people get wrong about it, and how to read the sources", null],
  ["episode", "podcast", "Interview with a researcher who spent ten years on the question", 3120],
  ["video", "youtube", "A short explainer", 610],
  ["web", "web", "Notes from a reading group, chapter by chapter", null],
  ["video", "youtube", "Debate: two views on the same evidence, moderated", 5400],
  ["episode", "podcast", "The history in twenty minutes", 1260],
].map(([type, source, title, duration], i) => ({
  id: `sample:${i}`,
  type: type as SearchResult["type"],
  source: source as SearchResult["source"],
  title: title as string,
  url: `https://example.com/${i}`,
  thumbnail: null,
  duration_s: duration as number | null,
  // Web rows carry no author and the others a short one, like most real
  // results: a long one wraps the meta line on a phone and makes the
  // skeleton rows taller than the rows that replace them.
  author: source === "web" ? null : "Lectures",
  meta: {},
}));

interface ResultRowProps {
  result: SearchResult;
  query: string;
  stagedUrls: Set<string>;
  full: boolean;
  onToggle: (result: SearchResult) => void;
  onBlocked: () => void;
  onPointerPick: () => void;
}

function ResultRow({
  result: r,
  query,
  stagedUrls,
  full,
  onToggle,
  onBlocked,
  onPointerPick,
}: ResultRowProps) {
  const checked = stagedUrls.has(r.url);
  // The compilation is full and this row isn't in it: the whole row reads as
  // out of reach, not just its checkbox, so it never looks clickable.
  const blocked = full && !checked;
  const kind = kindFromResultType(r.type, r.url);
  const domain = domainOf(kind, r.url);
  return (
    <li>
      <label
        onPointerDown={onPointerPick}
        onClick={blocked ? onBlocked : undefined}
        aria-disabled={blocked || undefined}
        // No fill when picked: the checkbox says it, the row doesn't
        // say it twice.
        className={cn(
          "flex items-center gap-4 rounded-lg px-3.5 py-4 transition-[background-color,opacity]",
          blocked ? "cursor-not-allowed opacity-40" : "hover:bg-muted/50 cursor-pointer",
        )}
      >
        <Checkbox
          checked={checked}
          disabled={blocked}
          onCheckedChange={() => onToggle(r)}
        />
        {/* One block in the skeleton: the article placeholder's drawn lines
            would otherwise come out as a stack of tiny bars. */}
        <span skullet-block="" className="shrink-0">
          <SourceMedia
            kind={kind}
            url={r.url}
            thumbnail={r.thumbnail}
            duration={formatDuration(r.duration_s ?? null)}
          />
        </span>
        <span className="flex min-w-0 flex-1 flex-col gap-1.5">
          <span className="line-clamp-2 text-sm leading-snug">
            {highlightMatch(r.title, query)}
          </span>
          <span className="text-muted-foreground flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-1 text-xs sm:flex-nowrap sm:overflow-hidden">
            <SourceTypePill kind={kind} className="shrink-0" />
            {domain && (
              <>
                <MetaSep />
                <span className="min-w-0 truncate">{domain}</span>
              </>
            )}
            {r.author && (
              <>
                <MetaSep />
                <span className="min-w-0 truncate">{r.author}</span>
              </>
            )}
            {kind.collection && <CollectionNote />}
          </span>
        </span>
      </label>
    </li>
  );
}

// Content-type filter chips above the results. Grouping is by MEDIUM (Video /
// Audio / Text), not by provider, so "YouTube" and "Video" can't disagree
// and a new platform folds into the matching type instead of adding a chip. Only
// shown when more than one type is present; counts are per type.
function TypeFilter({
  results,
  active,
  onChange,
}: {
  results: SearchResult[];
  active: string;
  onChange: (kind: string) => void;
}) {
  const counts: Record<string, number> = {};
  for (const r of results) {
    const k = kindFromResultType(r.type, r.url).medium;
    counts[k] = (counts[k] ?? 0) + 1;
  }
  const kinds = MEDIUM_ORDER.filter((k) => counts[k]);
  // Shown even with a single type: results stream in by provider, so hiding
  // the row until a second type lands would make it pop in under the bar and
  // push the list down (a whole line on a phone, where it sits alone).
  if (kinds.length === 0) return null;

  const chips = [
    { key: "all", label: "All", count: results.length },
    ...kinds.map((k) => ({
      key: k,
      label: mediumLabel(k),
      count: counts[k],
    })),
  ];

  return (
    // shadcn's line tabs: the current one carries the ink and a gold
    // underline, the rest stay quiet.
    // The row scrolls sideways when the types outgrow the screen, instead of
    // widening the whole page on a phone. The bottom padding keeps the active
    // underline, which hangs below the list, inside the scroll box.
    <Tabs
      value={active}
      onValueChange={(v) => onChange(String(v))}
      className="w-full min-w-0 overflow-x-auto pb-1.5 [scrollbar-width:none] sm:w-auto sm:flex-1 [&::-webkit-scrollbar]:hidden"
    >
      <TabsList variant="line" aria-label="Filter by type" className="w-max">
        {chips.map(({ key, label, count }) => (
          <TabsTrigger key={key} value={key} className="after:bg-primary px-2">
            {label}
            <span className="text-muted-foreground text-xs font-normal tabular-nums">
              {count}
            </span>
          </TabsTrigger>
        ))}
      </TabsList>
    </Tabs>
  );
}

// Result ordering. "relevance" keeps the backend's cross-provider ranking
// untouched; the others are client-side. Date isn't available across providers,
// so it's not offered. Results without a duration (web) sort last when ordering
// by length.
function sortResults(results: SearchResult[], sortBy: string): SearchResult[] {
  if (sortBy === "relevance") return results;
  const sorted = [...results];
  if (sortBy === "title") {
    sorted.sort((a, b) => a.title.localeCompare(b.title));
  } else if (sortBy === "duration-asc" || sortBy === "duration-desc") {
    const dir = sortBy === "duration-asc" ? 1 : -1;
    sorted.sort((a, b) => {
      if (a.duration_s == null && b.duration_s == null) return 0;
      if (a.duration_s == null) return 1;
      if (b.duration_s == null) return -1;
      return (a.duration_s - b.duration_s) * dir;
    });
  }
  return sorted;
}

const SORT_OPTIONS = [
  { value: "relevance", label: "Relevance" },
  { value: "duration-asc", label: "Shortest" },
  { value: "duration-desc", label: "Longest" },
  { value: "title", label: "Title A–Z" },
];

function SortSelect({
  value,
  onChange,
}: {
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    // Pushed to the far end of the chip row where the two share one, but only
    // there: on its own stacked line the auto margin would strand it against the
    // right edge, away from the chips it belongs with.
    <div className="flex shrink-0 items-center gap-2 text-sm sm:ml-auto">
      <span className="text-muted-foreground">Sort</span>
      <Select
        items={SORT_OPTIONS}
        value={value}
        onValueChange={(v) => typeof v === "string" && onChange(v)}
      >
        {/* Borderless: it reads as a word in the filter row, not a field. */}
        <SelectTrigger
          size="sm"
          aria-label="Sort results"
          className="hover:bg-muted/50 border-transparent bg-transparent px-2 dark:bg-transparent"
        >
          <SelectValue />
        </SelectTrigger>
        <SelectContent align="end">
          {SORT_OPTIONS.map((o) => (
            <SelectItem key={o.value} value={o.value}>
              {o.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}

// The sources a query reaches, shown as a row of bare glyphs under the bar
// so it's clear up front what Thothly searches: YouTube, podcasts and the
// open web. "Podcasts" (not "Apple Podcasts"): the iTunes index is just the
// keyless search engine over the open podcast ecosystem — it returns each show's
// own RSS feed, so the reach is podcasts at large, not Apple-only content.
// Third-party marks in their own colours, the one place the palette lets in
// outside hues: they are logos, not UI. Hexes from LobeHub's colour icons
// (Claude; Gemini draws its own gradient) or Simple Icons for the sources.
// Black-and-white brands (Wikipedia, OpenAI, Grok) keep the ink.
const BRAND = {
  youtube: "text-[#ff0000]",
  podcasts: "text-[#9933cc]",
  substack: "text-[#ff6719]",
  claude: "text-[#d97757]",
} as const;

const USES: {
  eyebrow: string;
  title: string;
  marks: React.ReactNode;
  marksLabel: string;
  topics: string[];
  examples: ExampleSlug[];
}[] = [
  {
    eyebrow: "EPUB and PDF",
    title: "A publication, not a reading list.",
    // Only what the app really reads, most used first: YouTube, podcasts
    // (any show, through its feed), Wikipedia, blogs such as Substack.
    marks: (
      <>
        <ProviderIcon provider="youtube" className={BRAND.youtube} />
        <PodcastIcon className={BRAND.podcasts} />
        <ProviderIcon provider="wikipedia" />
        <ProviderIcon provider="substack" className={BRAND.substack} />
      </>
    ),
    marksLabel: "From YouTube, podcasts, Wikipedia, Substack and more",
    topics: ["Stoicism", "The fall of Rome"],
    examples: ["on-anger", "stoicism"],
  },
  {
    eyebrow: "Markdown",
    title: "Your AI answers from the source.",
    marks: (
      <>
        <ProviderIcon provider="claude" className={BRAND.claude} />
        <ProviderIcon provider="openai" />
        <ProviderIcon provider="gemini-color" />
        <ProviderIcon provider="grok" />
      </>
    ),
    marksLabel: "Works with Claude, ChatGPT, Gemini, Grok and other AIs",
    topics: ["Next.js App Router", "How transformers work"],
    examples: ["how-transformers-work"],
  },
];

// The count of staged sources. At the limit it says so itself, in gold, where
// the count already sits (pane header on a desktop, bottom bar on a phone): a
// banner above the results would push them down under the pointer at the
// very click that fills the last slot.
// `tick` changes on each click on a row it can't take: the new key restarts
// its one flash.
function SourceCount({ count, tick = 0 }: { count: number; tick?: number }) {
  if (count < MAX_SOURCES) {
    return <span className="tabular-nums">{`${count} of ${MAX_SOURCES} sources`}</span>;
  }
  return (
    <span
      key={tick}
      className={cn("text-primary tabular-nums", tick > 0 && "count-flash")}
      title={SOURCES_FULL}
    >
      {`${count} of ${MAX_SOURCES} · Full`}
    </span>
  );
}

const SOURCES_FULL = `${MAX_SOURCES} sources is the limit for one compilation. Remove one to add another.`;

// ── helpers ──────────────────────────────────────────────────────────────────

function sentenceCase(s: string): string {
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function formatDuration(s: number | null): string | null {
  if (s == null) return null;
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  const ss = String(sec).padStart(2, "0");
  if (h > 0) return `${h}:${String(m).padStart(2, "0")}:${ss}`;
  return `${m}:${ss}`;
}

function looksLikeUrl(s: string): boolean {
  if (s === "" || /\s/.test(s)) return false;
  return /^https?:\/\//i.test(s) || /^[\w-]+(\.[\w-]+)+(\/.*)?$/.test(s);
}
