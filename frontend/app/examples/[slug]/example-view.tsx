"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";

import { AppHeader } from "@/components/app-header";
import { BackLink } from "@/components/back-link";
import { BookActions, CopyMarkdownButton, DownloadPdfButton } from "@/components/book-actions";
import { BookContents, BookFind, BookReader, ChapterSections, MobileBookBar } from "@/components/book";
import { countWords, splitBook } from "@/lib/book-md";
import { findActive } from "@/lib/find";
import { CompilationPane, WorkPane, Workspace } from "@/components/compilation-pane";
import { buttonVariants } from "@/components/ui/button";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { EXAMPLES, type Example, type ExampleSlug } from "@/lib/examples";
import { cn } from "@/lib/utils";

export function ExampleView({ slug }: { slug: ExampleSlug }) {
  const example: Example = EXAMPLES[slug];

  const mdUrl = `/examples/${slug}.md`;
  const epubUrl = `/examples/${slug}.epub`;
  const pdfUrl = example.pdf ? `/examples/${slug}.pdf` : undefined;
  const [md, setMd] = useState<string | null>(null);
  const [at, setAt] = useState(0);
  const [find, setFind] = useState("");
  const [findJump, setFindJump] = useState(0);
  const pickFound = (i: number) => {
    setAt(i);
    setFindJump((n) => n + 1);
  };
  const [view, setView] = useState<"markdown" | "formatted">("markdown");
  const asBook = example.view === "book" || view === "formatted";
  useEffect(() => {
    fetch(mdUrl)
      .then((r) => r.text())
      .then(setMd)
      .catch(() => {});
  }, [mdUrl]);
  const chapters = useMemo(() => (md ? splitBook(md) : []), [md]);
  const words = md ? countWords(md) : null;

  return (
    <div className="flex min-h-svh flex-col lg:h-svh">
      <AppHeader />
      <Workspace>
        <WorkPane label="Example">
          {asBook && (
            <MobileBookBar
              chapters={chapters}
              at={at}
              onGo={setAt}
              find={{ query: find, onQuery: setFind, onPick: pickFound }}
            />
          )}
          <BackLink href="/">Home</BackLink>
          {example.view === "markdown" && (
            <Tabs value={view} onValueChange={(v) => setView(v as "markdown" | "formatted")}>
              <TabsList aria-label="View">
                <TabsTrigger value="markdown">Markdown</TabsTrigger>
                <TabsTrigger value="formatted">Formatted</TabsTrigger>
              </TabsList>
            </Tabs>
          )}
          {asBook ? (
            <BookReader chapters={chapters} at={at} onGo={setAt} find={find} findJump={findJump} />
          ) : (
            md && (
              <pre className="text-foreground min-w-0 font-mono text-xs leading-relaxed whitespace-pre-wrap [overflow-wrap:anywhere]">
                {md}
              </pre>
            )
          )}
        </WorkPane>
        <CompilationPane
          eyebrow="Example"
          action={
            <Link
              href="/"
              className={cn(
                buttonVariants({ variant: "ghost", size: "sm" }),
                "text-muted-foreground -my-1.5 -mr-2.5",
              )}
            >
              Make your own
            </Link>
          }
          title={example.title}
          meta={`${example.from}${words != null ? ` · ~${words.toLocaleString("en-US")} words` : ""}`}
          footer={
            <div className="flex flex-col gap-2">
              <div className="flex flex-col gap-2">
                <BookActions
                  epubUrl={epubUrl}
                  pdfUrl={pdfUrl}
                  mdUrl={mdUrl}
                  title={example.title}
                  epubNote="For your e-reader"
                  pdfNote="For an e-ink tablet"
                  mdNote="For your AI"
                />
                <div className="grid auto-cols-fr grid-flow-col gap-2">
                  {pdfUrl && <DownloadPdfButton url={pdfUrl} />}
                  <CopyMarkdownButton md={md} />
                </div>
              </div>
              <p className="text-muted-foreground text-xs">
                EPUB for e-readers{pdfUrl && " · PDF for e-ink tablets"} · Markdown for AI
              </p>
            </div>
          }
        >
          {asBook ? (
            <>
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
            </>
          ) : (
            <p className="text-muted-foreground text-sm">
              The file as your AI gets it: one Markdown document, its sources listed first,
              each chapter marked with where it came from.
            </p>
          )}
        </CompilationPane>
      </Workspace>
    </div>
  );
}
