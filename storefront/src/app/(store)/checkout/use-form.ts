"use client";

import { type SubmitEvent, useRef, useState } from "react";

import type { Errors } from "@/lib/checkout-form";

/**
 * Which errors of a form to show: those of a field once the shopper has left it with something in
 * it, and all of them after a try to submit, with the focus on the first.
 */
export function useForm<T extends Record<string, string>>(
  values: T,
  check: (values: T) => Errors<T>,
  onValid: () => void,
) {
  const [left, setLeft] = useState<Partial<Record<keyof T, true>>>({});
  const [submitted, setSubmitted] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const errors = check(values);

  return {
    form: {
      ref: form,
      noValidate: true,
      onSubmit: (event: SubmitEvent<HTMLFormElement>) => {
        event.preventDefault();
        const first = Object.keys(values).find((field) => errors[field as keyof T]);
        if (first === undefined) return onValid();
        setSubmitted(true);
        form.current?.querySelector<HTMLElement>(`[name="${first}"]`)?.focus();
      },
    },
    error: (field: keyof T) => (submitted || left[field] ? errors[field] : undefined),
    onBlur: (field: keyof T) => {
      if (values[field]) setLeft((fields) => ({ ...fields, [field]: true }));
    },
  };
}
