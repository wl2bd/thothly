// What a compilation gives, for each use on the home page: real ones, made by
// the app from sources free to republish (backend/scripts/gen_examples.py) and
// shipped as files in /public/examples. `from` names the sources; `pdf` is set
// where a PDF ships too (a picture-heavy one is too large to keep in git). "On Anger" comes first: a filmed lecture edited into prose, bound
// with two essays. The reading ones open as a book; the AI one shows
// the Markdown file exactly as an AI would get it, with a formatted view beside
// it, since raw Markdown doesn't show at a glance that the content came through.
export const EXAMPLES = {
  "on-anger": { title: "On Anger", from: "1 video, 2 essays", view: "book", pdf: true },
  stoicism: { title: "Stoicism", from: "3 Wikipedia articles", view: "book" },
  "how-transformers-work": {
    title: "How transformers work",
    from: "3 Wikipedia articles",
    view: "markdown",
  },
} as const satisfies Record<string, Example>;

export interface Example {
  title: string;
  from: string;
  view: "book" | "markdown";
  pdf?: boolean;
}

export type ExampleSlug = keyof typeof EXAMPLES;

// The page that shows one example, so the home page cannot link to a slug that
// has no page.
export function examplePath(slug: ExampleSlug): string {
  return `/examples/${slug}`;
}
