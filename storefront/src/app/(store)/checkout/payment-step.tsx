"use client";

import type { ChangeEvent, ReactNode } from "react";

import { Field } from "@/components/field";
import { Notice } from "@/components/notice";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  type Card,
  checkCard,
  formatCardNumber,
  formatExpiry,
  TEST_CARD,
} from "@/lib/checkout-form";

import { StepHeading } from "./step-heading";
import { useForm } from "./use-form";

type PaymentStepProps = {
  card: Card;
  onCard: (card: Card) => void;
  /** Why the last payment did not work. */
  problem?: ReactNode;
  onDone: () => void;
};

export function PaymentStep({ card, onCard, problem, onDone }: PaymentStepProps) {
  const { form, error, onBlur } = useForm(card, (values) => checkCard(values, new Date()), onDone);

  const field = (name: keyof Card, format: (text: string) => string) => ({
    name,
    value: card[name],
    inputMode: "numeric" as const,
    // Browsers would offer the real cards of the shopper.
    autoComplete: "off",
    "aria-required": true,
    onBlur: () => onBlur(name),
    onChange: ({ target }: ChangeEvent<HTMLInputElement>) => {
      // Not while the shopper corrects something in the middle: it would move the cursor.
      const atEnd = target.selectionStart === target.value.length;
      const longer = target.value.length > card[name].length;
      onCard({ ...card, [name]: atEnd && longer ? format(target.value) : target.value });
    },
  });

  return (
    <form {...form} className="flex flex-col gap-6">
      <StepHeading>How do you want to pay?</StepHeading>
      {problem}
      <Notice
        title="This store is a demo. Don't enter a real card."
        action={
          <Button variant="outline" size="sm" onClick={() => onCard(TEST_CARD)}>
            Fill in the test card
          </Button>
        }
      >
        <p>
          Pay with the test card <span className="whitespace-nowrap">{TEST_CARD.number}</span>, any
          later date and any 3 digits.
        </p>
      </Notice>
      <div className="grid grid-cols-2 gap-x-4 gap-y-5">
        <div className="col-span-2">
          <Field id="card-number" label="Card number" error={error("number")}>
            {(control) => <Input {...control} {...field("number", formatCardNumber)} />}
          </Field>
        </div>
        <Field id="card-expiry" label="Expires" hint="Month and year" error={error("expiry")}>
          {(control) => (
            <Input {...control} {...field("expiry", formatExpiry)} placeholder="MM / YY" />
          )}
        </Field>
        <Field id="card-cvc" label="Security code" hint="On the back of the card" error={error("cvc")}>
          {(control) => <Input {...control} {...field("cvc", (text) => text)} maxLength={4} />}
        </Field>
      </div>
      <Button type="submit" size="lg" className="sm:self-start">
        Continue to review
      </Button>
    </form>
  );
}
