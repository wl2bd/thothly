"use client";

import { useEffect } from "react";

// The layout's no-flash script sets the theme before paint, but a notFound()
// thrown on a dynamic route (/examples/<unknown>) comes back as Next's error
// shell, rendered in the browser, where that inline script never runs. This
// applies the same choice once mounted, so the 404 isn't light for someone
// who picked dark.
export function ThemeRestore() {
  useEffect(() => {
    try {
      const t = localStorage.getItem("theme");
      const dark = t ? t === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
      document.documentElement.classList.toggle("dark", dark);
    } catch {
      /* storage blocked: the OS preference already decided in the script */
    }
  }, []);
  return null;
}
