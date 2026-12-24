import { ChevronRightIcon } from "lucide-react";
import Link from "next/link";

type BreadcrumbProps = {
  /** From the top; the last one is the current page if it has no href. */
  items: { label: string; href?: string }[];
};

export function Breadcrumb({ items }: BreadcrumbProps) {
  return (
    <nav aria-label="Breadcrumb">
      <ol className="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-sm text-muted-foreground">
        {items.map(({ label, href }, index) => (
          <li key={index} className="flex items-center gap-1.5">
            {index > 0 && <ChevronRightIcon aria-hidden className="size-3.5 shrink-0" />}
            {href ? (
              <Link
                href={href}
                className="rounded-sm underline-offset-4 transition-colors focus-ring hover:text-foreground hover:underline"
              >
                {label}
              </Link>
            ) : (
              <span aria-current="page" className="text-foreground">
                {label}
              </span>
            )}
          </li>
        ))}
      </ol>
    </nav>
  );
}
