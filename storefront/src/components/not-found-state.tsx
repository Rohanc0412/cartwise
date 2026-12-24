import { SearchXIcon } from "lucide-react";
import Link from "next/link";

import { SavedTheme } from "@/components/saved-theme";
import { Button } from "@/components/ui/button";

type NotFoundStateProps = { title: string; description: string };

/** The whole page when an address leads nowhere. */
export function NotFoundState({ title, description }: NotFoundStateProps) {
  return (
    <div className="flex flex-col items-start gap-6 py-10 sm:py-16">
      <SavedTheme />
      <SearchXIcon aria-hidden className="size-8 text-muted-foreground" />
      <div className="flex max-w-prose flex-col gap-2">
        <h1 className="text-4xl leading-tight font-medium">{title}</h1>
        <p className="text-muted-foreground">{description}</p>
      </div>
      <Button asChild>
        <Link href="/">Go to the home page</Link>
      </Button>
    </div>
  );
}
