"use client";

import { SearchIcon, XIcon } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cleanQuery } from "@/lib/search-params";

import type { UpdateSearch } from "./use-search-state";

const TYPING_DELAY_MS = 250;

/** The results follow what is typed here. */
export function SearchField({ q, onSearch }: { q: string; onSearch: UpdateSearch }) {
  const [text, setText] = useState(q);
  // The last text that went from here to the URL. Any other q comes from somewhere else, such as
  // the back button, and replaces the text; this one may arrive when the shopper has typed more.
  const [sent, setSent] = useState(q);
  const [seen, setSeen] = useState(q);
  if (q !== seen) {
    setSeen(q);
    if (q !== sent) {
      setText(q);
      setSent(q);
    }
  }

  const inputRef = useRef<HTMLInputElement>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  // The first change adds an entry to the history and the next ones replace it, so the back button
  // returns to the search before, not to the letter before.
  const typing = useRef(false);

  // Also runs when the page is hidden: a late change would then go to the URL of another page.
  useEffect(() => () => clearTimeout(timer.current), []);

  // The back button drops what is typed but not sent yet, also when the text of the search before
  // was the same and `q` therefore does not change.
  useEffect(() => {
    function onPopState() {
      clearTimeout(timer.current);
      typing.current = false;
      const current = cleanQuery(new URLSearchParams(window.location.search).get("q") ?? "");
      setText(current);
      setSent(current);
    }
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  function send(value: string) {
    clearTimeout(timer.current);
    const next = cleanQuery(value);
    setSent(next);
    if (next === cleanQuery(new URLSearchParams(window.location.search).get("q") ?? "")) return;
    onSearch({ q: next }, { replace: typing.current });
    typing.current = true;
  }

  return (
    <form
      action="/search"
      role="search"
      className="relative w-full max-w-3xl"
      onSubmit={(event) => {
        event.preventDefault();
        send(text);
        typing.current = false;
      }}
    >
      <SearchIcon
        aria-hidden
        className="pointer-events-none absolute inset-y-0 left-4 my-auto size-5 text-muted-foreground"
      />
      <Input
        ref={inputRef}
        type="search"
        name="q"
        aria-label="Search products"
        placeholder="Search products"
        autoComplete="off"
        enterKeyHint="search"
        value={text}
        onChange={(event) => {
          const { value } = event.target;
          setText(value);
          clearTimeout(timer.current);
          timer.current = setTimeout(() => send(value), TYPING_DELAY_MS);
        }}
        onBlur={() => {
          typing.current = false;
        }}
        className="h-12 pr-12 pl-12 md:text-base"
      />
      {text && (
        <Button
          variant="ghost"
          size="icon"
          aria-label="Clear the search"
          className="absolute inset-y-0 right-1 my-auto"
          onClick={() => {
            setText("");
            send("");
            inputRef.current?.focus();
          }}
        >
          <XIcon aria-hidden />
        </Button>
      )}
    </form>
  );
}
