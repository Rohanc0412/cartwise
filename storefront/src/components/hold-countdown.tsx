"use client";

import { useEffect, useEffectEvent, useState } from "react";

import { cn } from "@/lib/utils";

/** From here on the countdown looks urgent. */
export const WARNING_SECONDS = 60;
const RADIUS = 20;
const LENGTH = 2 * Math.PI * RADIUS;

const plural = (count: number, unit: string) => `${count} ${unit}${count === 1 ? "" : "s"}`;

type CountdownRingProps = { secondsLeft: number; totalSeconds: number };

/** How long the items stay on hold: a ring that empties, and the time in words and digits. */
export function CountdownRing({ secondsLeft, totalSeconds }: CountdownRingProps) {
  const minutes = Math.floor(secondsLeft / 60);
  const seconds = secondsLeft % 60;
  const urgent = secondsLeft < WARNING_SECONDS;
  let text = "Items on hold for you";
  if (secondsLeft === 0) text = "The hold has ended";
  else if (urgent) text = "Under a minute left";

  return (
    <div className={cn("flex items-center gap-3", urgent && "text-warning")}>
      {/* Read out when it changes, which is not every second. */}
      <p
        role="status"
        className={cn("text-right text-sm", urgent ? "font-medium" : "text-muted-foreground")}
      >
        {text}
      </p>
      <div
        role="timer"
        aria-label={`${plural(minutes, "minute")} ${plural(seconds, "second")} left on hold`}
        className="relative size-12 shrink-0"
      >
        <svg aria-hidden viewBox="0 0 48 48" className="size-full -rotate-90 fill-none stroke-4">
          <circle cx="24" cy="24" r={RADIUS} className="stroke-border" />
          <circle
            cx="24"
            cy="24"
            r={RADIUS}
            strokeDasharray={LENGTH}
            strokeDashoffset={LENGTH * (1 - Math.min(1, secondsLeft / totalSeconds))}
            className={urgent ? "stroke-warning" : "stroke-primary"}
          />
        </svg>
        <span
          aria-hidden
          className="absolute inset-0 flex items-center justify-center text-xs font-medium tabular-nums"
        >
          {minutes}:{String(seconds).padStart(2, "0")}
        </span>
      </div>
    </div>
  );
}

type HoldCountdownProps = {
  /** Times of the clock of this computer, in milliseconds. */
  startedAt: number;
  endsAt: number;
  onEnd: () => void;
};

/** Counts down in the browser. Give it the id of the hold as key. */
export function HoldCountdown({ startedAt, endsAt, onEnd }: HoldCountdownProps) {
  const [now, setNow] = useState(() => Date.now());
  // From the clock and not by counting ticks: background tabs and sleeping computers skip some.
  const secondsLeft = Math.max(0, Math.ceil((endsAt - now) / 1000));
  const ended = secondsLeft === 0;
  const end = useEffectEvent(onEnd);

  useEffect(() => {
    if (ended) {
      end();
      return;
    }
    const timer = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(timer);
  }, [ended]);

  return <CountdownRing secondsLeft={secondsLeft} totalSeconds={(endsAt - startedAt) / 1000} />;
}
