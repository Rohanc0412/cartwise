"use client";

import { type ReactNode, useEffect, useRef } from "react";

type StepHeadingProps = { children: ReactNode; description?: string };

/** Takes the focus when its step opens, so the keyboard and screen readers start there. */
export function StepHeading({ children, description }: StepHeadingProps) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    heading.current?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }, []);
  return (
    <div className="flex flex-col gap-1">
      <h2
        ref={heading}
        tabIndex={-1}
        className="text-2xl font-semibold outline-none"
      >
        {children}
      </h2>
      {description && <p className="text-sm text-muted-foreground">{description}</p>}
    </div>
  );
}
