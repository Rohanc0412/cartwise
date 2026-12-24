"use client";

import { MonitorIcon, MoonIcon, SunIcon } from "lucide-react";
import { useId, useSyncExternalStore } from "react";

import { getTheme, setTheme, subscribeToTheme, THEMES, type Theme } from "@/lib/theme";

const OPTIONS = {
  system: { label: "System", Icon: MonitorIcon },
  light: { label: "Light", Icon: SunIcon },
  dark: { label: "Dark", Icon: MoonIcon },
};

export function ThemeToggle() {
  const name = useId();
  const theme = useSyncExternalStore<Theme>(subscribeToTheme, getTheme, () => "system");

  return (
    <fieldset className="inline-flex rounded-md border border-input p-0.5">
      <legend className="sr-only">Theme</legend>
      {THEMES.map((value) => {
        const { label, Icon } = OPTIONS[value];
        return (
          <label
            key={value}
            title={label}
            className="relative flex size-9 cursor-pointer items-center justify-center rounded-sm text-muted-foreground transition-colors hover:text-foreground has-checked:bg-foreground has-checked:text-background has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ring"
          >
            <input
              type="radio"
              name={name}
              value={value}
              checked={theme === value}
              onChange={() => setTheme(value)}
              className="absolute inset-0 cursor-pointer appearance-none outline-none"
            />
            <Icon aria-hidden className="size-4" />
            <span className="sr-only">{label}</span>
          </label>
        );
      })}
    </fieldset>
  );
}
