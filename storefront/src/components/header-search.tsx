"use client";

import { SearchIcon } from "lucide-react";
import { usePathname } from "next/navigation";
import { useState } from "react";

import { SearchCombobox } from "@/components/search-combobox";
import { SEARCH_FORM, SearchShortcut } from "@/components/search-form";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

/** The search box of the header; its suggestions open as soon as it has the focus. */
export function HeaderSearch() {
  const pathname = usePathname();
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);

  // The search page has its own, bigger box.
  if (pathname === "/search") return <div className="hidden flex-1 lg:block" />;

  return (
    <SearchCombobox
      text={text}
      onTextChange={(next) => {
        setText(next);
        setOpen(true);
      }}
      open={open}
      onNavigate={() => {
        setText("");
        setOpen(false);
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape" && open) {
          event.preventDefault(); // Would also delete the text.
          setOpen(false);
        } else if (event.key === "ArrowDown") {
          event.preventDefault();
          setOpen(true);
        }
      }}
    >
      {(input, list) => (
        // Without JavaScript, or before it starts, this is a normal form.
        <form action="/search" role="search" className={SEARCH_FORM}>
          <div className="relative flex-1">
            <Input
              {...input}
              required
              onFocus={() => setOpen(true)}
              onBlur={() => setOpen(false)}
              // Opens the list again after Escape.
              onClick={() => setOpen(true)}
              className="lg:pr-20"
            />
            {!text && <SearchShortcut />}
          </div>
          <Button type="submit" variant="secondary" size="icon" aria-label="Search">
            <SearchIcon aria-hidden />
          </Button>
          {list && (
            <div className="absolute inset-x-0 top-full z-50 mt-2 flex max-h-[70dvh] flex-col rounded-lg border bg-popover text-popover-foreground shadow-lg duration-150 ease-out animate-in fade-in-0">
              {list}
            </div>
          )}
        </form>
      )}
    </SearchCombobox>
  );
}
