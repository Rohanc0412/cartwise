"use client";

import { type ComponentProps, useState } from "react";

import { Field } from "@/components/field";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  checkDetails,
  cleanDetails,
  type Details,
  MAX_LINE,
  NO_DETAILS,
} from "@/lib/checkout-form";

import { StepHeading } from "./step-heading";
import { useForm } from "./use-form";

type FieldSpec = Pick<ComponentProps<"input">, "autoComplete" | "inputMode" | "type"> & {
  name: keyof Details;
  label: string;
  hint?: string;
  /** Takes half the width of the others. */
  short?: boolean;
};

const FIELDS: FieldSpec[] = [
  { name: "name", label: "Full name", autoComplete: "name" },
  {
    name: "email",
    label: "Email",
    hint: "Kept with your order. This is a demo, so no email is sent.",
    autoComplete: "email",
    type: "email",
  },
  { name: "line1", label: "Street address", autoComplete: "address-line1" },
  { name: "line2", label: "Apartment or suite (optional)", autoComplete: "address-line2" },
  { name: "city", label: "City", autoComplete: "address-level2" },
  {
    name: "region",
    label: "State",
    autoComplete: "address-level1",
    short: true,
  },
  {
    name: "postal_code",
    label: "ZIP code",
    autoComplete: "postal-code",
    inputMode: "numeric",
    short: true,
  },
];

type DetailsStepProps = { initial: Details | null; onDone: (details: Details) => void };

export function DetailsStep({ initial, onDone }: DetailsStepProps) {
  const [details, setDetails] = useState(initial ?? NO_DETAILS);
  const { form, error, onBlur } = useForm(details, checkDetails, () =>
    onDone(cleanDetails(details)),
  );
  return (
    <form {...form} className="flex flex-col gap-6">
      <StepHeading description="We ship within the United States.">
        Where should it go?
      </StepHeading>
      <div className="grid grid-cols-2 gap-x-4 gap-y-5 sm:grid-cols-4">
        {FIELDS.map(({ name, label, hint, short, ...input }) => (
          <div key={name} className={short ? undefined : "col-span-2"}>
            <Field id={`checkout-${name}`} label={label} hint={hint} error={error(name)}>
              {(control) => (
                <Input
                  {...control}
                  {...input}
                  name={name}
                  maxLength={MAX_LINE}
                  aria-required={name !== "line2"}
                  value={details[name]}
                  onChange={(event) => setDetails({ ...details, [name]: event.target.value })}
                  onBlur={() => onBlur(name)}
                />
              )}
            </Field>
          </div>
        ))}
      </div>
      <Button type="submit" size="lg" className="sm:self-start">
        Continue to payment
      </Button>
    </form>
  );
}
