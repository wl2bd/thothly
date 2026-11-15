import type { Metadata } from "next";
import { notFound } from "next/navigation";

import { EXAMPLES, type ExampleSlug } from "@/lib/examples";
import { ExampleView } from "./example-view";

type Props = { params: Promise<{ slug: string }> };

function exampleOf(slug: string): ExampleSlug | null {
  return Object.hasOwn(EXAMPLES, slug) ? (slug as ExampleSlug) : null;
}

// The tab names the example, the way About names itself.
export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const slug = exampleOf((await params).slug);
  return slug ? { title: `${EXAMPLES[slug].title} (example) - Thothly` } : {};
}

export default async function ExamplePage({ params }: Props) {
  const slug = exampleOf((await params).slug);
  if (!slug) notFound();
  return <ExampleView slug={slug} />;
}
