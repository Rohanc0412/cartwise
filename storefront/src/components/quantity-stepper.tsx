"use client";

import { MinusIcon, PlusIcon } from "lucide-react";
import { useId } from "react";

import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";

type QuantityStepperProps = {
  value: number;
  onValueChange: (value: number) => void;
  max?: number;
  disabled?: boolean;
  /** Small and without a visible label, for a line of the cart. */
  productTitle?: string;
};

/** Whole numbers from 1 to `max`, by the buttons, by typing or with the arrow keys. */
export function QuantityStepper({
  value,
  onValueChange,
  max = 99,
  disabled,
  productTitle,
}: QuantityStepperProps) {
  const id = useId();
  const set = (next: number) => onValueChange(Math.min(max, Math.max(1, next)));
  const button = "h-full rounded-none";
  const of = productTitle ? ` of ${productTitle}` : "";
  return (
    <div className="flex flex-col gap-2">
      <Label htmlFor={id} className={productTitle && "sr-only"}>
        Quantity{of}
      </Label>
      <div
        className={cn(
          "flex w-fit items-center rounded-md border border-input bg-card",
          productTitle ? "h-10" : "h-12",
        )}
      >
        <Button
          variant="ghost"
          size="icon"
          className={button}
          aria-label={`One less${of}`}
          disabled={disabled || value <= 1}
          onClick={() => set(value - 1)}
        >
          <MinusIcon aria-hidden />
        </Button>
        <input
          id={id}
          inputMode="numeric"
          autoComplete="off"
          role="spinbutton"
          aria-valuenow={value}
          aria-valuemin={1}
          aria-valuemax={max}
          disabled={disabled}
          value={value}
          onFocus={(event) => event.target.select()}
          onChange={(event) => set(Number(event.target.value.replace(/\D/g, "")))}
          onKeyDown={(event) => {
            const step = { ArrowUp: 1, ArrowDown: -1 }[event.key];
            if (step === undefined) return;
            event.preventDefault();
            set(value + step);
          }}
          className="h-full w-12 bg-transparent text-center text-base tabular-nums focus-ring disabled:opacity-50"
        />
        <Button
          variant="ghost"
          size="icon"
          className={button}
          aria-label={`One more${of}`}
          disabled={disabled || value >= max}
          onClick={() => set(value + 1)}
        >
          <PlusIcon aria-hidden />
        </Button>
      </div>
    </div>
  );
}
