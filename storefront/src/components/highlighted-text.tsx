import { matchWords } from "@/lib/search-text";

/** The text with the words of a search marked. */
export function HighlightedText({ text, query }: { text: string; query: string }) {
  return matchWords(text, query).map(({ text: part, match }, index) =>
    match ? (
      <mark key={index} className="rounded-sm bg-highlight text-inherit">
        {part}
      </mark>
    ) : (
      part
    ),
  );
}
