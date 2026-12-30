"use client";

import { useQueryClient } from "@tanstack/react-query";
import { ArrowLeftIcon, ChevronDownIcon } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useEffectEvent, useRef, useState } from "react";

import { useCartActions } from "@/components/cart-context";
import { CheckoutProgress, type Step } from "@/components/checkout-progress";
import { HoldCountdown } from "@/components/hold-countdown";
import { Notice } from "@/components/notice";
import { OrderItems } from "@/components/order-items";
import { formatPrice, Price } from "@/components/price";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api/client";
import { formatUnits, productOf } from "@/lib/cart";
import { cartQuery } from "@/lib/cart-queries";
import { abandonCheckout, cancelCheckout, isUnclear, placeOrder, startCheckout } from "@/lib/checkout";
import { checkCard, describeCard, NO_CARD, toAddress } from "@/lib/checkout-form";
import { type Attempt, getCheckout, type Hold, setCheckout, useCheckoutState } from "@/lib/checkout-store";

import { CheckoutSkeleton } from "./checkout-skeleton";
import { DetailsStep } from "./details-step";
import { PaymentStep } from "./payment-step";
import { HoldEndedDialog, type Problem, ProblemView, toProblem } from "./problems";
import { ReviewStep } from "./review-step";

const cardIsComplete = (card: typeof NO_CARD) =>
  Object.keys(checkCard(card, new Date())).length === 0;

/** The step is in the address, so the back button leads to the step before. */
function openStep(step: Step) {
  const address = step === "details" ? "/checkout" : `/checkout?step=${step}`;
  window.history.pushState(null, "", address);
}

export function CheckoutView() {
  const client = useQueryClient();
  const router = useRouter();
  const wanted = useSearchParams().get("step");
  const { write } = useCartActions();
  const state = useCheckoutState();
  const [card, setCard] = useState(NO_CARD);
  /** True from the start, because the page begins by putting the cart on hold. */
  const [reserving, setReserving] = useState(true);
  const [paying, setPaying] = useState(false);
  const [problem, setProblem] = useState<Problem | null>(null);
  /** The API's reason why the last payment did not work. */
  const [declined, setDeclined] = useState<string | null>(null);
  const [ended, setEnded] = useState(false);
  const [dialogOpen, setDialogOpen] = useState(false);
  /** How the total changed with a new hold. */
  const [change, setChange] = useState<string | null>(null);
  const here = useRef(false);
  const leaving = useRef<ReturnType<typeof setTimeout>>(undefined);
  // State would come too late for a second click before the next render.
  const payRunning = useRef(false);

  async function reserve() {
    const before = getCheckout().hold;
    try {
      const hold = await startCheckout(client);
      if (!here.current) {
        void cancelCheckout(hold.checkout.checkout_id);
        return;
      }
      setCheckout({ hold, attempt: null });
      setProblem(null);
      setEnded(false);
      setDialogOpen(false);
      setDeclined(null);
      setChange(
        before && before.checkout.total !== hold.checkout.total
          ? `The total was ${formatPrice(before.checkout.total)} and is now ${formatPrice(hold.checkout.total)}.`
          : null,
      );
    } catch (error) {
      // Loads the cart again: its stock is the reason, or it has changed in another tab.
      const cart = await client.fetchQuery(cartQuery).catch(() => undefined);
      setProblem(toProblem(error, cart));
      if (getCheckout().hold) setDialogOpen(true);
    }
    setReserving(false);
  }

  function reserveAgain() {
    setReserving(true);
    void reserve();
  }

  const enter = useEffectEvent(() => {
    here.current = true;
    const { hold, attempt } = getCheckout();
    // A payment that is still unclear must be finished first, whatever happened to its hold.
    if (hold && (attempt || (!hold.outdated && hold.endsAt > Date.now()))) {
      setReserving(false);
      return;
    }
    if (hold) setCheckout({ hold: null });
    void reserve();
  });

  const leave = useEffectEvent(() => {
    here.current = false;
    // Next.js keeps the page for the back button; it must then start from the beginning.
    setCard(NO_CARD);
    setReserving(true);
    setProblem(null);
    setDeclined(null);
    setEnded(false);
    setDialogOpen(false);
    setChange(null);
    if (!payRunning.current) void abandonCheckout();
  });

  useEffect(() => {
    // In development React enters, leaves and enters every page. The timers skip all but the last.
    clearTimeout(leaving.current);
    const entering = setTimeout(() => enter(), 0);
    return () => {
      clearTimeout(entering);
      leaving.current = setTimeout(() => leave(), 0);
    };
  }, []);

  async function fixStock(short: Extract<Problem, { kind: "stock" }>["short"]) {
    setReserving(true);
    for (const { item, available } of short) {
      const product = productOf(item);
      const edit =
        available > 0
          ? ({ kind: "update", product, quantity: available } as const)
          : ({ kind: "remove", product } as const);
      // If one fails, the next try to reserve says what is still missing.
      await write(edit).catch(() => {});
    }
    await reserve();
  }

  async function removeSoldOut(hold: Hold) {
    const { checkout } = hold;
    for (const { product_id: id } of checkout.sold_out_items) {
      await write({ kind: "remove", product: { id } }).catch(() => {});
    }
    // These items were never part of the hold, so it stays right.
    setCheckout({ hold: { ...hold, checkout: { ...checkout, sold_out_items: [] } } });
  }

  function endHold() {
    setEnded(true);
    // During a payment, its answer decides.
    if (!payRunning.current && !getCheckout().attempt) setDialogOpen(true);
  }

  async function pay() {
    const { hold, details, attempt: unfinished } = getCheckout();
    if (payRunning.current || !hold || !details) return;
    if (ended && !unfinished) return setDialogOpen(true);

    let attempt: Attempt;
    if (unfinished) {
      attempt = unfinished;
    } else {
      const { token, label } = describeCard(card);
      attempt = {
        key: crypto.randomUUID(),
        request: {
          checkout_id: hold.checkout.checkout_id,
          payment_token: token,
          email: details.email,
          shipping_address: toAddress(details),
        },
        card: label,
      };
    }
    payRunning.current = true;
    setPaying(true);
    setDeclined(null);
    setCheckout({ attempt });
    try {
      const order = await placeOrder(attempt);
      const record = { order, address: attempt.request.shipping_address, images: hold.images };
      setReserving(true); // Shows the skeleton until the next page is there.
      setCheckout({
        hold: null,
        attempt: null,
        details: null,
        orders: [record, ...getCheckout().orders],
      });
      router.replace(`/order/${order.order_id}`);
    } catch (error) {
      if (isUnclear(error) || !(error instanceof ApiError)) return; // The attempt stays.
      setCheckout({ attempt: null });
      if (error.code === "checkout_not_active" || error.code === "checkout_not_found") {
        setEnded(true);
        setDialogOpen(true);
      } else {
        setDeclined(`${error.message.replace(/\.$/, "")}.`);
        openStep("payment");
      }
    } finally {
      payRunning.current = false;
      setPaying(false);
    }
  }

  if (!state) return <CheckoutSkeleton />;
  const { hold, details, attempt, orders } = state;
  const showProblem = problem && !(problem.kind === "error" && hold);
  if (showProblem || !hold) {
    if (reserving && !showProblem) return <CheckoutSkeleton />;
    return (
      <div className="flex flex-col gap-8">
        <h1 className="text-4xl leading-tight font-medium">Checkout</h1>
        <ProblemView
          // Without a hold and a problem, the shopper has just signed out.
          problem={problem ?? { kind: "empty" }}
          busy={reserving}
          lastOrderId={orders[0]?.order.order_id}
          onRetry={reserveAgain}
          onFix={(short) => void fixStock(short)}
        />
      </div>
    );
  }

  // The address can ask for a step that is not possible yet, for example after a reload.
  let step: Step = "details";
  if (attempt) step = "review";
  else if (details && (wanted === "payment" || wanted === "review")) {
    step = wanted === "review" && cardIsComplete(card) ? "review" : "payment";
  }
  const unclear = attempt !== null && !paying;
  const { checkout, images } = hold;
  const soldOut = checkout.sold_out_items;
  const units = checkout.items.reduce((sum, { quantity }) => sum + quantity, 0);
  const order = <OrderItems items={checkout.items} total={checkout.total} images={images} />;

  return (
    <div className="flex flex-col gap-6">
      {/* Stays on the screen, so the time is always in view. */}
      <div className="sticky top-0 z-10 -mx-4 -mt-6 flex min-h-16 items-center justify-between gap-4 border-b bg-background px-4 py-2 sm:-mx-6 sm:px-6 lg:-mx-8 lg:-mt-8 lg:px-8">
        <h1 className="text-xl font-medium">Checkout</h1>
        <HoldCountdown
          key={checkout.checkout_id}
          startedAt={hold.startedAt}
          endsAt={hold.endsAt}
          onEnd={endHold}
        />
      </div>
      <CheckoutProgress current={step} onStep={attempt ? undefined : openStep} />
      {/* On small screens the total comes first, and the review shows the items before Pay. */}
      {step !== "review" && (
        <details className="group rounded-lg bg-muted lg:hidden">
          <summary className="flex cursor-pointer list-none items-center gap-2 rounded-lg px-4 py-3 text-sm font-medium focus-ring [&::-webkit-details-marker]:hidden">
            <ChevronDownIcon aria-hidden className="size-4 shrink-0 group-open:rotate-180" />
            Your order, {formatUnits(units)}
            <Price amount={checkout.total} size="sm" className="ml-auto" />
          </summary>
          <div className="px-4 pt-2 pb-4">{order}</div>
        </details>
      )}

      <div className="grid items-start gap-8 lg:grid-cols-3 lg:gap-12">
        <div className="flex min-w-0 flex-col gap-6 lg:col-span-2">
          {soldOut.length > 0 && (
            <Notice
              variant="warning"
              title="Sold out, so not part of this order"
              action={
                <Button variant="outline" size="sm" onClick={() => void removeSoldOut(hold)}>
                  {soldOut.length === 1 ? "Remove it from your cart" : "Remove them from your cart"}
                </Button>
              }
            >
              <ul>
                {soldOut.map(({ product_id, title }) => (
                  <li key={product_id}>{title}</li>
                ))}
              </ul>
            </Notice>
          )}
          {change && (
            <Notice variant="warning" title="Your items are on hold again, at a new total">
              <p>{change}</p>
            </Notice>
          )}
          {ended && !dialogOpen && !attempt && (
            <Notice
              variant="warning"
              title="Your items are no longer on hold"
              action={
                <Button variant="outline" size="sm" onClick={reserveAgain} loading={reserving}>
                  Reserve again
                </Button>
              }
            />
          )}

          {step === "details" && (
            <DetailsStep
              initial={details}
              onDone={(next) => {
                setCheckout({ details: next });
                openStep("payment");
              }}
            />
          )}
          {step === "payment" && (
            <PaymentStep
              card={card}
              onCard={setCard}
              onDone={() => openStep("review")}
              problem={
                declined && (
                  <Notice variant="destructive" title="The payment didn't go through">
                    <p>{declined}</p>
                  </Notice>
                )
              }
            />
          )}
          {step === "review" && details && (
            <ReviewStep
              address={attempt?.request.shipping_address ?? toAddress(details)}
              email={attempt?.request.email ?? details.email}
              card={attempt?.card ?? describeCard(card).label}
              total={checkout.total}
              order={
                <div className="flex flex-col gap-4 rounded-lg bg-muted p-4 sm:p-6 lg:hidden">
                  <h3 className="text-base font-semibold">Your order</h3>
                  {order}
                </div>
              }
              paying={paying}
              unclear={unclear}
              onEdit={openStep}
              onPay={() => void pay()}
              problem={
                unclear && (
                  <Notice variant="destructive" title="We don't know yet if your order went through">
                    <p>
                      The store didn&apos;t answer. Check your connection, then try again: it
                      continues the same payment, so you can&apos;t pay twice.
                    </p>
                  </Notice>
                )
              }
            />
          )}

          {!attempt && (
            <Button asChild variant="ghost" className="-ml-4 self-start">
              <Link href="/cart">
                <ArrowLeftIcon aria-hidden />
                Back to cart
              </Link>
            </Button>
          )}
        </div>

        <section
          aria-labelledby="order-title"
          className="hidden flex-col gap-4 rounded-lg bg-muted p-6 lg:flex"
        >
          <h2 id="order-title" className="text-xl font-semibold">
            Your order
          </h2>
          {order}
        </section>
      </div>

      <HoldEndedDialog
        open={dialogOpen}
        onOpenChange={setDialogOpen}
        reserving={reserving}
        failed={problem?.kind === "error" && !reserving}
        onReserve={reserveAgain}
      />
    </div>
  );
}
