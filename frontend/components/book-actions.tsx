"use client";

import { Kbd } from "@/components/ui/kbd";
import { useState, useSyncExternalStore } from "react";
import { Check, ChevronDownIcon, Copy, DownloadIcon, ExternalLinkIcon } from "lucide-react";

import { Button, buttonVariants } from "@/components/ui/button";
import { Tooltip } from "@/components/ui/tooltip";
import { useShortcut } from "@/lib/shortcuts";
import { cn } from "@/lib/utils";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

// Copies the book's Markdown, to paste into an AI. With `shortcut`, C does the
// same and the button says so. A blocked clipboard changes nothing: Download
// remains the way out.
export function CopyMarkdownButton({
  md,
  shortcut = false,
  tip,
}: {
  md: string | null;
  shortcut?: boolean;
  tip?: string;
}) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    if (!md) return;
    try {
      await navigator.clipboard.writeText(md);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      /* clipboard blocked; Download remains the fallback */
    }
  }
  useShortcut("c", () => void copy(), shortcut && !!md);
  const button = (
    <Button
      type="button"
      variant="outline"
      onClick={copy}
      disabled={!md}
      aria-keyshortcuts={shortcut ? "C" : undefined}
      className="w-full"
    >
      {copied ? <Check /> : <Copy />}
      {/* Both labels share one grid cell, the idle one hidden, so "Copied" never
          widens the button or shifts its row. */}
      <span className="grid">
        <span className={cn("col-start-1 row-start-1", copied && "invisible")}>Copy for AI</span>
        <span className={cn("col-start-1 row-start-1", !copied && "invisible")}>Copied</span>
      </span>
      {shortcut && <Kbd>C</Kbd>}
    </Button>
  );
  return tip ? <Tooltip content={tip}>{button}</Tooltip> : button;
}

// The PDF, typeset for the page of an e-ink tablet: beside the copy for an AI,
// under the gold EPUB, so a tablet's owner never has to open the menu for it.
export function DownloadPdfButton({ url }: { url: string }) {
  return (
    <a href={url} download className={cn(buttonVariants({ variant: "outline" }))}>
      <DownloadIcon />
      PDF
    </a>
  );
}

// The finished book's one primary action: a menu that downloads it (EPUB,
// PDF or Markdown) or sends it to an e-reader. There is no one standard for that last
// step, so it offers
// the paths that exist: the device's own share sheet (phones and tablets:
// Kindle, Apple Books, Kobo, Play Books apps…), Amazon's official Send to
// Kindle page, and plain instructions for everything else.
const KINDLE_URL = "https://www.amazon.com/sendtokindle";

// File sharing is a phone/tablet capability; the item only appears where the
// browser can actually hand a file to the system share sheet.
function canShareFiles() {
  try {
    return (
      typeof navigator.canShare === "function" &&
      navigator.canShare({ files: [new File([""], "book.epub", { type: "application/epub+zip" })] })
    );
  } catch {
    return false;
  }
}
const noSubscribe = () => () => {};

export function BookActions({
  epubUrl,
  pdfUrl,
  mdUrl,
  title,
  epubNote,
  pdfNote,
  mdNote,
}: {
  epubUrl: string;
  // Absent when this book has no PDF.
  pdfUrl?: string;
  mdUrl: string;
  title: string;
  epubNote: string;
  pdfNote?: string;
  mdNote: string;
}) {
  const shareable = useSyncExternalStore(noSubscribe, canShareFiles, () => false);
  const [help, setHelp] = useState(false);

  async function share() {
    try {
      const blob = await (await fetch(epubUrl)).blob();
      const name = `${title.trim() || "compilation"}.epub`;
      await navigator.share({
        files: [new File([blob], name, { type: "application/epub+zip" })],
        title,
      });
    } catch {
      /* dismissed or blocked; Download remains */
    }
  }

  return (
    <>
      {/* A split button: the common case, the EPUB, in one click (as D does);
          the chevron holds the PDF, the Markdown and the e-reader paths. */}
      <div className="flex min-w-0 flex-1">
        <a
          href={epubUrl}
          download
          title={epubNote}
          className={cn(buttonVariants(), "flex-1 gap-2 rounded-r-none bg-clip-border")}
        >
          <DownloadIcon />
          Download EPUB
          <Kbd>D</Kbd>
        </a>
        <DropdownMenu>
          <DropdownMenuTrigger
            render={
              <Button
                size="icon"
                aria-label="More ways to get it"
                // A short inset hairline, not a full-height border: it marks the
                // menu without cutting the button in two.
                className="relative rounded-l-none bg-clip-border before:absolute before:inset-y-2.5 before:left-0 before:w-px before:bg-primary-foreground/15"
              />
            }
          >
            <ChevronDownIcon />
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="min-w-60">
            <DropdownMenuGroup>
              <DropdownMenuLabel>Download</DropdownMenuLabel>
              <DropdownMenuItem className="py-2" render={<a href={epubUrl} download />}>
                <span className="flex flex-col">
                  <span>EPUB</span>
                  <span className="text-muted-foreground text-xs">{epubNote}</span>
                </span>
              </DropdownMenuItem>
              {pdfUrl && (
                <DropdownMenuItem className="py-2" render={<a href={pdfUrl} download />}>
                  <span className="flex flex-col">
                    <span>PDF</span>
                    <span className="text-muted-foreground text-xs">{pdfNote}</span>
                  </span>
                </DropdownMenuItem>
              )}
              <DropdownMenuItem className="py-2" render={<a href={mdUrl} download />}>
                <span className="flex flex-col">
                  <span>Markdown</span>
                  <span className="text-muted-foreground text-xs">{mdNote}</span>
                </span>
              </DropdownMenuItem>
            </DropdownMenuGroup>
            <DropdownMenuSeparator />
          <DropdownMenuGroup>
            <DropdownMenuLabel>Send to an e-reader</DropdownMenuLabel>
            {shareable && (
              <DropdownMenuItem onClick={share} className="py-2">
                Share…
              </DropdownMenuItem>
            )}
            <DropdownMenuItem
              className="py-2"
              render={<a href={KINDLE_URL} target="_blank" rel="noreferrer" />}
            >
              Kindle
              <ExternalLinkIcon className="text-muted-foreground ml-auto" />
            </DropdownMenuItem>
            <DropdownMenuItem className="py-2" onClick={() => setHelp(true)}>
              Kobo and other e-readers
            </DropdownMenuItem>
          </DropdownMenuGroup>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      <Dialog open={help} onOpenChange={setHelp}>
        <DialogContent className="gap-5 p-6 sm:max-w-md">
          <DialogHeader className="pr-8">
            <DialogTitle>Put it on your e-reader</DialogTitle>
            <DialogDescription>Download the EPUB first, then:</DialogDescription>
          </DialogHeader>
          <dl className="flex flex-col gap-4 text-sm">
            <div>
              <dt className="font-medium">Kobo</dt>
              <dd className="text-muted-foreground">
                Save it to the Dropbox or Google Drive linked to your Kobo, or copy
                it over USB.
              </dd>
            </div>
            <div>
              <dt className="font-medium">PocketBook, Boox{!pdfUrl && ", reMarkable"}</dt>
              <dd className="text-muted-foreground">
                Each has its own send-by-email address or app, set up in the
                device&apos;s settings. USB works on all of them.
              </dd>
            </div>
            <div>
              <dt className="font-medium">Any e-reader over USB</dt>
              <dd className="text-muted-foreground">
                Plug it in and drop the file into its books folder.
              </dd>
            </div>
            {pdfUrl && (
              <div>
                <dt className="font-medium">reMarkable and other e-ink tablets</dt>
                <dd className="text-muted-foreground">
                  Take the PDF instead: its pages are laid out for a tablet&apos;s
                  screen. Send it with the tablet&apos;s own app.
                </dd>
              </div>
            )}
          </dl>
        </DialogContent>
      </Dialog>
    </>
  );
}
