"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";

/** About eight lines. */
const LONG_TEXT = 600;

type FoldableTextProps = {
  text: string;
  /** What the button opens: "Read the full review". */
  moreLabel: string;
};

/** Text of any length with its paragraphs; a long one starts folded. */
export function FoldableText({ text, moreLabel }: FoldableTextProps) {
  const [open, setOpen] = useState(false);
  const long = text.length > LONG_TEXT;
  const folded = long && !open;
  return (
    <div className="flex max-w-prose flex-col items-start gap-2 wrap-anywhere">
      {folded ? (
        // Without line breaks, so blank lines take no space from the preview.
        <p className="line-clamp-6">{text}</p>
      ) : (
        <div className="flex flex-col gap-3">
          {text
            .split(/\s*\n\s*/)
            .filter(Boolean)
            .map((paragraph, index) => (
              <p key={index}>{paragraph}</p>
            ))}
        </div>
      )}
      {long && (
        <Button
          variant="link"
          className="h-auto px-0 py-1"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          {open ? "Show less" : moreLabel}
        </Button>
      )}
    </div>
  );
}
