import type { Metadata } from "next";
import Link from "next/link";

import { AppHeader } from "@/components/app-header";
import { ThemeRestore } from "@/components/theme-restore";
import { buttonVariants } from "@/components/ui/button";

export const metadata: Metadata = {
  title: "Page not found - Thothly",
};

// A dead or mistyped link, or an example that doesn't exist: the workspace's
// header, so the way on is where it always is, and the same short screen as a
// crashed page (ErrorScreen).
export default function NotFound() {
  return (
    <div className="flex min-h-screen flex-col">
      <ThemeRestore />
      <AppHeader />
      <main
        id="main"
        className="mx-auto flex w-full max-w-sm flex-1 flex-col justify-center gap-4 px-4 py-24"
      >
        <h1 className="text-xl font-medium">This page doesn&rsquo;t exist</h1>
        <p className="text-muted-foreground text-sm">
          The link may be mistyped or out of date. Start from the home page.
        </p>
        <div className="flex gap-2">
          <Link href="/" className={buttonVariants({ size: "sm" })}>
            Go home
          </Link>
          <Link href="/about" className={buttonVariants({ size: "sm", variant: "outline" })}>
            About Thothly
          </Link>
        </div>
      </main>
    </div>
  );
}
