"use client";

import { ImageOffIcon } from "lucide-react";
import Image from "next/image";
import { useState } from "react";

import { cn } from "@/lib/utils";

type ProductPhotoProps = {
  src: string | null;
  /** Empty when the text next to the photo already names it. */
  alt: string;
  /** The width on the page, for choosing the file; the default fits a product card. */
  sizes?: string;
  preload?: boolean;
  /** Less space around the photo, and a placeholder without text. */
  thumbnail?: boolean;
};

/** Fills its parent with the photo, or with a placeholder if there is none or it fails to load. */
export function ProductPhoto({
  src,
  alt,
  sizes = "(min-width: 80rem) 18rem, (min-width: 48rem) 33vw, 50vw",
  preload,
  thumbnail,
}: ProductPhotoProps) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null);

  if (!src || src === failedSrc) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-2 text-sm text-mat-foreground">
        <ImageOffIcon aria-hidden className={thumbnail ? "size-4" : "size-6"} />
        {!thumbnail && "No photo"}
      </div>
    );
  }
  return (
    <Image
      src={src}
      alt={alt}
      fill
      sizes={sizes}
      preload={preload}
      onError={() => setFailedSrc(src)}
      className={cn("object-contain mix-blend-multiply", thumbnail ? "p-1" : "p-4")}
    />
  );
}
