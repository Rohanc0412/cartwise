"use client";

import { useEffect, useRef, useState } from "react";

import { SearchCombobox } from "@/components/search-combobox";
import { Dialog, DialogDescription, DialogPanel, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";

/** Search from anywhere: Ctrl+K or ⌘K opens and closes it. */
export function CommandPalette() {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  // There is no button that opens it, so it remembers where the focus was.
  const returnTo = useRef<Element | null>(null);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      const shortcut = (event.ctrlKey || event.metaKey) && !event.shiftKey && !event.altKey;
      if (!shortcut || event.key.toLowerCase() !== "k") return;
      event.preventDefault(); // Some browsers put the focus into their own search.
      setText("");
      setOpen((current) => {
        if (!current) returnTo.current = document.activeElement;
        return !current;
      });
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  function close() {
    setOpen(false);
    setText("");
  }

  return (
    <Dialog open={open} onOpenChange={(next) => (next ? setOpen(true) : close())}>
      <DialogPanel
        className="top-4 left-1/2 max-h-[calc(100dvh-2rem)] w-[calc(100%-2rem)] max-w-2xl -translate-x-1/2 gap-0 overflow-hidden rounded-lg border p-0 data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 sm:top-24 sm:max-h-[calc(100dvh-12rem)]"
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          if (returnTo.current instanceof HTMLElement) returnTo.current.focus();
        }}
      >
        <DialogTitle className="sr-only">Search the store</DialogTitle>
        <DialogDescription className="sr-only">
          Move with the arrow keys, open with Enter, close with Escape.
        </DialogDescription>
        <SearchCombobox text={text} onTextChange={setText} open={open} onNavigate={close}>
          {(input, list) => (
            <>
              <div className="border-b py-4 pr-16 pl-4">
                <Input {...input} />
              </div>
              {list}
              <p
                aria-hidden
                className="hidden gap-4 border-t px-5 py-3 text-xs text-muted-foreground sm:flex"
              >
                <span>↑ ↓ to move</span>
                <span>Enter to open</span>
                <span>Esc to close</span>
              </p>
            </>
          )}
        </SearchCombobox>
      </DialogPanel>
    </Dialog>
  );
}
