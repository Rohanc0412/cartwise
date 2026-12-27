import { XIcon } from "lucide-react";

type FilterChipProps = {
  /** The active filter: "Under $25". */
  label: string;
  onRemove: () => void;
};

/** An active filter above a list. The whole chip removes it. */
export function FilterChip({ label, onRemove }: FilterChipProps) {
  return (
    <button
      type="button"
      aria-label={`Remove filter: ${label}`}
      onClick={onRemove}
      className="inline-flex min-h-8 max-w-full cursor-pointer items-center gap-1.5 rounded-md bg-secondary py-1 pr-2 pl-3 text-left text-sm text-secondary-foreground transition-colors focus-ring hover:bg-secondary-hover"
    >
      <span className="truncate">{label}</span>
      <XIcon aria-hidden className="size-4 shrink-0 text-muted-foreground" />
    </button>
  );
}
