// Works with the words of a search text: which of them a title contains, and how to spell them.

const WORDS = /[\p{L}\p{N}]+/gu;
// An excluded word or phrase, as search-api reads it: -steel, -"stainless steel".
const EXCLUDED = /(^|\s)-+("[^"]*"?|\S+)/g;
// Too common to be worth a highlight.
const COMMON = new Set("a an and are as at by for from in is it of on or the to with".split(" "));

/** A rough stem, so "gloves" also matches "Glove". */
function stem(word: string): string {
  const lower = word.toLowerCase();
  if (lower.length <= 3) return lower;
  if (lower.endsWith("ies")) return `${lower.slice(0, -3)}y`;
  if (/(s|x|z|ch|sh)es$/.test(lower)) return lower.slice(0, -2);
  return /[^s]s$/.test(lower) ? lower.slice(0, -1) : lower;
}

export type TextPart = { text: string; match: boolean };

/** Splits a text at the words that are also in the query. The parts together are the text. */
export function matchWords(text: string, query: string): TextPart[] {
  const words = query.replace(EXCLUDED, " ").match(WORDS) ?? [];
  const wanted = new Set(words.filter((word) => !COMMON.has(word.toLowerCase())).map(stem));
  const parts: TextPart[] = [];
  let end = 0;
  for (const word of text.matchAll(WORDS)) {
    if (!wanted.has(stem(word[0]))) continue;
    if (word.index > end) parts.push({ text: text.slice(end, word.index), match: false });
    parts.push({ text: word[0], match: true });
    end = word.index + word[0].length;
  }
  if (end < text.length) parts.push({ text: text.slice(end), match: false });
  return parts;
}

/** How many letters to add, remove or change to turn one word into the other. */
function editDistance(a: string, b: string): number {
  let previous = Array.from({ length: b.length + 1 }, (_, index) => index);
  for (let i = 1; i <= a.length; i++) {
    const current = [i];
    for (let j = 1; j <= b.length; j++) {
      const change = previous[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1);
      current.push(Math.min(change, previous[j] + 1, current[j - 1] + 1));
    }
    previous = current;
  }
  return previous[b.length];
}

/**
 * The query with each misspelled word replaced by the nearest word of the labels, which come from
 * autocomplete. Null when nothing is close enough, or everything is spelled as in the labels.
 */
export function suggestSpelling(query: string, labels: string[]): string | null {
  const known = [
    ...new Set(labels.flatMap((label) => label.toLowerCase().match(/\p{L}{3,}/gu) ?? [])),
  ];
  const stems = new Set(known.map(stem));
  let changed = false;
  const suggestion = query.replace(/\p{L}{4,}/gu, (word) => {
    const lower = word.toLowerCase();
    if (stems.has(stem(lower))) return word;
    const limit = lower.length < 6 ? 1 : 2;
    let best: { word: string; distance: number } | null = null;
    for (const candidate of known) {
      const distance = editDistance(lower, candidate);
      if (distance <= limit && distance < (best?.distance ?? Infinity)) {
        best = { word: candidate, distance };
      }
    }
    if (!best) return word;
    changed = true;
    return best.word;
  });
  return changed ? suggestion : null;
}
