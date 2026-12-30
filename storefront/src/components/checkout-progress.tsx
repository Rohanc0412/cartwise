"use client";

import { CheckIcon } from "lucide-react";

import { cn } from "@/lib/utils";

export const STEPS = ["details", "payment", "review"] as const;
export type Step = (typeof STEPS)[number];

const LABELS: Record<Step, string> = {
  details: "Details",
  payment: "Payment",
  review: "Review",
};

type CheckoutProgressProps = {
  current: Step;
  /** Finished steps are buttons that lead back. Without it, they are only text. */
  onStep?: (step: Step) => void;
};

export function CheckoutProgress({ current, onStep }: CheckoutProgressProps) {
  const position = STEPS.indexOf(current);
  return (
    <nav aria-label="Checkout steps">
      <ol className="flex items-center gap-2 text-sm sm:gap-3">
        {STEPS.map((step, index) => {
          const done = index < position;
          const content = (
            <>
              <span
                aria-hidden
                className={cn(
                  "flex size-6 shrink-0 items-center justify-center rounded-full border text-xs font-medium tabular-nums",
                  index <= position
                    ? "border-primary bg-primary text-primary-foreground"
                    : "border-input text-muted-foreground",
                )}
              >
                {done ? <CheckIcon className="size-4" /> : index + 1}
              </span>
              {LABELS[step]}
              {done && <span className="sr-only">, done</span>}
            </>
          );
          const layout = "flex items-center gap-2 py-2";
          return (
            <li
              key={step}
              aria-current={step === current ? "step" : undefined}
              className={cn(
                "flex items-center gap-2 whitespace-nowrap sm:gap-3",
                step === current ? "font-medium" : "text-muted-foreground",
              )}
            >
              {index > 0 && <span aria-hidden className="h-px w-3 bg-input sm:w-8" />}
              {done && onStep ? (
                <button
                  type="button"
                  onClick={() => onStep(step)}
                  className={cn(
                    layout,
                    "cursor-pointer rounded-sm text-foreground underline-offset-4 focus-ring hover:underline",
                  )}
                >
                  {content}
                </button>
              ) : (
                <span className={layout}>{content}</span>
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
