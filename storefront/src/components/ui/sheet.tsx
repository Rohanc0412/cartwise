"use client";

import type { ComponentProps } from "react";

import {
  Dialog,
  DialogClose,
  DialogDescription,
  DialogHeader,
  DialogPanel,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { cn } from "@/lib/utils";

export const Sheet = Dialog;
export const SheetTrigger = DialogTrigger;
export const SheetClose = DialogClose;
export const SheetHeader = DialogHeader;
export const SheetTitle = DialogTitle;
export const SheetDescription = DialogDescription;

const SIDES = {
  right:
    "inset-y-0 right-0 w-11/12 max-w-md border-l data-[state=closed]:slide-out-to-right data-[state=open]:slide-in-from-right",
  left: "inset-y-0 left-0 w-11/12 max-w-md border-r data-[state=closed]:slide-out-to-left data-[state=open]:slide-in-from-left",
  bottom:
    "inset-x-0 bottom-0 max-h-[85dvh] rounded-t-lg border-t data-[state=closed]:slide-out-to-bottom data-[state=open]:slide-in-from-bottom",
};

type SheetContentProps = ComponentProps<typeof DialogPanel> & { side?: keyof typeof SIDES };

export function SheetContent({ side = "right", className, ...props }: SheetContentProps) {
  return <DialogPanel className={cn(SIDES[side], className)} {...props} />;
}

/** The middle of a sheet; it scrolls, so header and footer stay in view. */
export function SheetBody({ className, ...props }: ComponentProps<"div">) {
  return <div className={cn("-mx-6 min-h-0 flex-1 overflow-y-auto px-6", className)} {...props} />;
}

export function SheetFooter({ className, ...props }: ComponentProps<"div">) {
  return <div className={cn("flex flex-col gap-2", className)} {...props} />;
}
