"use client";

import { Tabs } from "radix-ui";

import { ProductPhoto } from "@/components/product-photo";

type PhotoGalleryProps = {
  /** Without photos the gallery shows the placeholder. */
  images: string[];
  title: string;
};

const LARGE = "(min-width: 80rem) 36rem, (min-width: 64rem) 50vw, 100vw";

/** One large photo, and small ones to choose from: by click, or with the arrow keys. */
export function PhotoGallery({ images, title }: PhotoGalleryProps) {
  if (images.length < 2) {
    return (
      <div className="relative aspect-product overflow-hidden rounded-md bg-mat">
        <ProductPhoto src={images[0] ?? null} alt={title} sizes={LARGE} preload />
      </div>
    );
  }
  return (
    // The ring lies outside the photo, because the mat is light in both themes.
    <Tabs.Root defaultValue="0" className="flex flex-col gap-3">
      {images.map((image, index) => (
        <Tabs.Content
          key={image}
          value={String(index)}
          className="relative aspect-product overflow-hidden rounded-md bg-mat focus-ring"
        >
          <ProductPhoto
            src={image}
            alt={`${title}, photo ${index + 1}`}
            sizes={LARGE}
            preload={index === 0}
          />
        </Tabs.Content>
      ))}
      <Tabs.List aria-label="Photos" className="flex gap-2 overflow-x-auto p-1">
        {images.map((image, index) => (
          <Tabs.Trigger
            key={image}
            value={String(index)}
            aria-label={`Photo ${index + 1} of ${images.length}`}
            className="relative aspect-product w-14 shrink-0 cursor-pointer overflow-hidden rounded-md bg-mat ring-foreground ring-offset-2 ring-offset-background focus-ring hover:ring-1 data-[state=active]:ring-2"
          >
            <ProductPhoto src={image} alt="" sizes="4rem" thumbnail />
          </Tabs.Trigger>
        ))}
      </Tabs.List>
    </Tabs.Root>
  );
}
