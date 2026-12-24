"use client";

import { ImageOffIcon } from "lucide-react";
import Image from "next/image";
import { useState } from "react";

type ProductPhotoProps = {
  src: string | null;
  alt: string;
  preload?: boolean;
};

/** Fills its parent with the photo, or with a placeholder if there is none or it fails to load. */
export function ProductPhoto({ src, alt, preload }: ProductPhotoProps) {
  const [failedSrc, setFailedSrc] = useState<string | null>(null);

  if (!src || src === failedSrc) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-2 text-sm text-mat-foreground">
        <ImageOffIcon aria-hidden className="size-6" />
        No photo
      </div>
    );
  }
  return (
    <Image
      src={src}
      alt={alt}
      fill
      sizes="(min-width: 80rem) 18rem, (min-width: 48rem) 33vw, 50vw"
      preload={preload}
      onError={() => setFailedSrc(src)}
      className="object-contain p-4 mix-blend-multiply"
    />
  );
}
