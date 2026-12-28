/** The first letters of the first and the last word: "Maya de la Torre" gives "MT". */
export function initials(name: string): string {
  const words = name.trim().split(/\s+/);
  const ends = words.length > 1 ? [words[0], words[words.length - 1]] : words;
  // Array.from keeps letters whole that JavaScript stores in two parts.
  return ends.map((word) => Array.from(word)[0] ?? "").join("").toUpperCase();
}
