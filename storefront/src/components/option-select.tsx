"use client";

import { useId } from "react";

import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

type OptionSelectProps<Value extends string> = {
  label: string;
  value: Value;
  /** The text of each value, in the order of the list. */
  options: Record<Value, string>;
  onValueChange: (value: Value) => void;
};

/**
 * A select for the sort or filter above a list. Its label is in front; on phones only screen
 * readers get it, because the values explain themselves.
 */
export function OptionSelect<Value extends string>({
  label,
  value,
  options,
  onValueChange,
}: OptionSelectProps<Value>) {
  const id = useId();
  return (
    <div className="flex items-center gap-2">
      <Label htmlFor={id} className="sr-only shrink-0 font-normal text-muted-foreground sm:not-sr-only">
        {label}
      </Label>
      <Select value={value} onValueChange={(next) => onValueChange(next as Value)}>
        <SelectTrigger id={id} className="sm:w-48">
          {/* Radix alone shows the text only after React starts. */}
          <SelectValue>{options[value]}</SelectValue>
        </SelectTrigger>
        <SelectContent>
          {(Object.entries(options) as [Value, string][]).map(([option, text]) => (
            <SelectItem key={option} value={option}>
              {text}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );
}
