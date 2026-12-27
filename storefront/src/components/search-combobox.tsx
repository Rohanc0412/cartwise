"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { CornerDownLeftIcon, SearchIcon } from "lucide-react";
import { useRouter } from "next/navigation";
import {
  type ComponentProps,
  type KeyboardEvent,
  type ReactNode,
  useEffect,
  useId,
  useState,
} from "react";

import { Skeleton } from "@/components/ui/skeleton";
import { categoryHref, listedCategories } from "@/lib/categories";
import { CATEGORY_CACHE_SECONDS, fetchCategories } from "@/lib/catalog-queries";
import { cleanQuery, searchHref } from "@/lib/search-params";
import { MIN_SUGGEST_LENGTH, type Suggestion, suggestionsQuery } from "@/lib/search-queries";
import { useDebounced } from "@/lib/use-debounced";

const SUGGEST_DELAY_MS = 120;
const POPULAR_CATEGORIES = 6;

const GROUPS: { type: Suggestion["type"]; title: string }[] = [
  { type: "product", title: "Products" },
  { type: "brand", title: "Brands" },
  { type: "category", title: "Categories" },
];

type Option = { label: string; url: string };
type Group = { title: string; options: Option[] };

/** Suggestions for the text, or popular categories while there is none. */
function useGroups(text: string, enabled: boolean) {
  const typed = text.trim().length >= MIN_SUGGEST_LENGTH;
  const query = suggestionsQuery(useDebounced(text, SUGGEST_DELAY_MS));
  const suggestions = useQuery({
    ...query,
    enabled: enabled && typed && query.enabled,
    placeholderData: keepPreviousData,
  });
  // The same request as in the category menu, which usually has the answer already.
  const categories = useQuery({
    queryKey: ["categories", "top"],
    queryFn: ({ signal }) => fetchCategories(undefined, signal),
    staleTime: CATEGORY_CACHE_SECONDS * 1000,
    enabled: enabled && !typed,
  });

  let groups: Group[] = [];
  if (typed) {
    groups = GROUPS.map(({ type, title }) => ({
      title,
      options: (suggestions.data ?? []).filter((suggestion) => suggestion.type === type),
    }));
  } else if (categories.data) {
    const popular = listedCategories(categories.data.flatMap(({ children }) => children));
    groups = [
      {
        title: "Popular categories",
        options: popular
          .slice(0, POPULAR_CATEGORIES)
          .map((category) => ({ label: category.name, url: categoryHref(category) })),
      },
    ];
  }
  const active = typed ? suggestions : categories;
  return {
    groups: groups.filter(({ options }) => options.length > 0),
    typed,
    isPending: active.isPending,
    isError: active.isError,
  };
}

type SearchComboboxProps = {
  text: string;
  onTextChange: (text: string) => void;
  /** Whether the list shows. */
  open: boolean;
  /** Runs when the shopper follows an option. */
  onNavigate: () => void;
  /** Runs for the keys that the list does not use. */
  onKeyDown?: (event: KeyboardEvent<HTMLInputElement>) => void;
  /** Places the input and the list, which is null while it is closed. */
  children: (input: ComponentProps<"input">, list: ReactNode) => ReactNode;
};

/**
 * The search input with its suggestions, for the header and the command palette. The focus stays in
 * the input: the arrow keys move a highlight through the list, and Enter follows it.
 */
export function SearchCombobox({
  text,
  onTextChange,
  open,
  onNavigate,
  onKeyDown,
  children,
}: SearchComboboxProps) {
  const router = useRouter();
  const id = useId();
  const listId = `${id}-list`;
  const { groups, typed, isPending, isError } = useGroups(text, open);
  const [active, setActive] = useState(0);

  const q = cleanQuery(text);
  // First comes the search itself, so Enter without an arrow key searches for the text.
  const search: Option[] = q ? [{ label: q, url: searchHref({ q }) }] : [];
  const options = [...search, ...groups.flatMap((group) => group.options)];
  // Without a text nothing is chosen until an arrow key is pressed.
  const [moved, setMoved] = useState(false);
  const activeIndex = q || moved ? Math.min(active, options.length - 1) : -1;
  const optionId = (index: number) => `${id}-option-${index}`;

  useEffect(() => {
    if (open && activeIndex >= 0) {
      document.getElementById(`${id}-option-${activeIndex}`)?.scrollIntoView({ block: "nearest" });
    }
  }, [open, id, activeIndex]);

  function reset() {
    setActive(0);
    setMoved(false);
  }

  function follow(url: string) {
    reset();
    onNavigate();
    router.push(url);
  }

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.nativeEvent.isComposing) return;
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (open && step && options.length > 0) {
      event.preventDefault();
      const start = activeIndex === -1 && step === -1 ? 0 : activeIndex;
      setActive((start + step + options.length) % options.length);
      setMoved(true);
    } else if (event.key === "Enter") {
      event.preventDefault();
      const option = options[Math.max(activeIndex, 0)];
      if (activeIndex >= 0 && option) follow(option.url);
    } else {
      onKeyDown?.(event);
    }
  }

  const input: ComponentProps<"input"> = {
    type: "search",
    name: "q",
    role: "combobox",
    "aria-label": "Search products",
    "aria-expanded": open,
    "aria-controls": open ? listId : undefined,
    "aria-autocomplete": "list",
    "aria-activedescendant": open && activeIndex >= 0 ? optionId(activeIndex) : undefined,
    autoComplete: "off",
    autoCorrect: "off",
    spellCheck: false,
    enterKeyHint: "search",
    placeholder: "Search products",
    value: text,
    onChange: (event) => {
      reset();
      onTextChange(event.target.value);
    },
    onKeyDown: handleKeyDown,
  };

  function renderOption(option: Option, index: number, content: ReactNode) {
    return (
      <div
        key={option.url}
        id={optionId(index)}
        role="option"
        aria-selected={index === activeIndex}
        onMouseMove={() => {
          if (index === activeIndex) return;
          setActive(index);
          setMoved(true);
        }}
        onClick={() => follow(option.url)}
        className="group flex min-h-10 cursor-pointer items-center gap-3 rounded-md px-3 py-2 text-sm leading-5 aria-selected:bg-accent"
      >
        {content}
        <CornerDownLeftIcon
          aria-hidden
          className="ml-auto hidden size-4 shrink-0 text-muted-foreground group-aria-selected:block"
        />
      </div>
    );
  }

  // The place of each group's first option in the whole list.
  const starts = groups.map((_, position) =>
    groups
      .slice(0, position)
      .reduce((total, group) => total + group.options.length, search.length),
  );

  let note: string | null = null;
  if (isError) note = typed ? "Suggestions didn't load. Enter still searches." : "Type to search.";
  else if (typed && !isPending && groups.length === 0) note = "No suggestions for this text.";

  const list = open ? (
    <>
      <div
        id={listId}
        role="listbox"
        aria-label="Suggestions"
        // It scrolls with the highlight, so Tab must not stop at it as at other scrolling parts.
        tabIndex={-1}
        // Keeps the focus in the input.
        onMouseDown={(event) => event.preventDefault()}
        className="flex min-h-0 flex-col gap-2 overflow-y-auto p-2 outline-none"
      >
        {search.map((option, index) =>
          renderOption(
            option,
            index,
            <>
              <SearchIcon aria-hidden className="size-4 shrink-0 text-muted-foreground" />
              <span className="truncate">
                Search for <span className="font-medium">“{option.label}”</span>
              </span>
            </>,
          ),
        )}
        {groups.map((group, position) => (
          <div key={group.title} role="group" aria-labelledby={`${id}-group-${position}`}>
            <div
              id={`${id}-group-${position}`}
              role="presentation"
              className="px-3 py-1 text-xs text-muted-foreground"
            >
              {group.title}
            </div>
            {group.options.map((option, index) =>
              renderOption(
                option,
                starts[position] + index,
                <span className="truncate">{option.label}</span>,
              ),
            )}
          </div>
        ))}
      </div>
      {isPending && groups.length === 0 && (typed || !q) && (
        <div className="flex flex-col gap-3 px-5 pt-1 pb-4">
          <Skeleton variant="text" className="w-3/4" />
          <Skeleton variant="text" className="w-1/2" />
          <Skeleton variant="text" className="w-2/3" />
        </div>
      )}
      <p role="status" className={note ? "px-5 pt-1 pb-4 text-sm text-muted-foreground" : "sr-only"}>
        {note ?? (typed && !isPending ? `${options.length} suggestions` : "")}
      </p>
    </>
  ) : null;

  return children(input, list);
}
