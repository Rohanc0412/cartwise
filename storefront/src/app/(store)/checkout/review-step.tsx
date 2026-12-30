"use client";

import { type ReactNode, useEffect, useState } from "react";

import { formatPrice } from "@/components/price";
import { Button } from "@/components/ui/button";
import type { ShippingAddress } from "@/lib/checkout-form";

import { StepHeading } from "./step-heading";

const SLOW_MS = 5_000;

export function AddressLines({ address }: { address: ShippingAddress }) {
  const { name, line1, line2, city, region, postal_code } = address;
  return (
    <address className="text-sm leading-6 wrap-anywhere not-italic">
      {name}
      <br />
      {line1}
      {line2 && `, ${line2}`}
      <br />
      {city}, {region} {postal_code}
    </address>
  );
}

function Row({ title, onEdit, children }: { title: string; onEdit?: () => void; children: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-4 py-4">
      <div className="flex min-w-0 flex-col gap-1">
        <h3 className="text-sm text-muted-foreground">{title}</h3>
        {children}
      </div>
      {onEdit && (
        <Button
          variant="ghost"
          size="sm"
          aria-label={`Change: ${title}`}
          onClick={onEdit}
          className="-mt-1.5 -mr-3"
        >
          Change
        </Button>
      )}
    </div>
  );
}

/** Tells that a long payment is still alive. */
function PayingText() {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setSlow(true), SLOW_MS);
    return () => clearTimeout(timer);
  }, []);
  return slow
    ? "This takes longer than usual. Keep this page open: you won't pay twice."
    : "Placing your order…";
}

type ReviewStepProps = {
  address: ShippingAddress;
  email: string;
  card: string;
  total: string;
  /** What is bought, for screens where it is not next to the step. */
  order: ReactNode;
  problem?: ReactNode;
  paying: boolean;
  /** The last payment may have worked, so nothing can change until that is known. */
  unclear: boolean;
  onEdit: (step: "details" | "payment") => void;
  onPay: () => void;
};

export function ReviewStep({
  address,
  email,
  card,
  total,
  order,
  problem,
  paying,
  unclear,
  onEdit,
  onPay,
}: ReviewStepProps) {
  const fixed = paying || unclear;
  return (
    <div className="flex flex-col gap-6">
      <StepHeading>Is everything right?</StepHeading>
      <div className="divide-y border-y">
        <Row title="Ship to" onEdit={fixed ? undefined : () => onEdit("details")}>
          <AddressLines address={address} />
          <p className="text-sm wrap-anywhere">{email}</p>
        </Row>
        <Row title="Pay with" onEdit={fixed ? undefined : () => onEdit("payment")}>
          <p className="text-sm">{card}</p>
        </Row>
      </div>
      {order}
      {problem}
      <div className="flex flex-col gap-3">
        {/* `loading` disables it for clicks and for screen readers, but the focus stays on it. */}
        <Button size="lg" onClick={onPay} loading={paying} className="sm:self-start">
          {unclear ? "Try again" : `Pay ${formatPrice(total)}`}
        </Button>
        <p role="status" className="text-sm text-muted-foreground">
          {paying ? <PayingText /> : null}
        </p>
      </div>
    </div>
  );
}
