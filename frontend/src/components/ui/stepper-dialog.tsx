// Multi-step modal in the design-reference style: steps rail on the left, step content on the right.
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { Check, X } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

export function StepperDialogContent({ title, steps, step, heading, description, footer, children, aside }: {
  title: string;
  steps: readonly string[];
  step: number;
  heading?: ReactNode;
  description?: ReactNode;
  footer: ReactNode;
  children: ReactNode;
  /** Optional content under the steps rail (e.g. an illustration or hint). */
  aside?: ReactNode;
}) {
  return (
    <DialogPrimitive.Portal>
      <DialogPrimitive.Overlay className="fixed inset-0 z-40 bg-slate-900/45 backdrop-blur-[2px]" />
      <DialogPrimitive.Content className="fixed left-1/2 top-1/2 z-50 flex max-h-[90vh] w-[calc(100vw-2rem)] max-w-4xl -translate-x-1/2 -translate-y-1/2 flex-col overflow-hidden rounded-xl border bg-card shadow-2xl focus:outline-none">
        <div className="flex items-center justify-between border-b px-6 py-4">
          <DialogPrimitive.Title className="text-lg font-bold tracking-tight">{title}</DialogPrimitive.Title>
          <DialogPrimitive.Description className="sr-only">{`Step ${step + 1} of ${steps.length}: ${steps[step]}`}</DialogPrimitive.Description>
          <DialogPrimitive.Close className="rounded p-1 text-muted-foreground hover:bg-muted" aria-label="Close"><X className="size-5" /></DialogPrimitive.Close>
        </div>
        <div className="grid min-h-0 flex-1 md:grid-cols-[230px_1fr]">
          <div className="hidden flex-col justify-between border-r bg-muted/40 md:flex">
            <ol className="relative space-y-1 p-4" aria-label="Steps">
              {steps.map((s, i) => (
                <li key={s} aria-current={i === step ? "step" : undefined}
                  className={cn("flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm", i === step ? "bg-card font-semibold text-foreground shadow-card" : i < step ? "text-foreground" : "text-muted-foreground")}>
                  <span className={cn("flex size-6 shrink-0 items-center justify-center rounded-full text-xs font-semibold",
                    i < step ? "bg-success text-white" : i === step ? "bg-primary text-white" : "border bg-card")}>
                    {i < step ? <Check className="size-3.5" strokeWidth={3} /> : i + 1}
                  </span>
                  {s}
                </li>
              ))}
            </ol>
            {aside && <div className="p-4">{aside}</div>}
          </div>
          <div className="min-h-[380px] overflow-y-auto px-6 py-5">
            {heading && <h3 className="text-lg font-bold tracking-tight">{heading}</h3>}
            {description && <p className="mt-1 text-sm text-muted-foreground">{description}</p>}
            <div className={cn((heading || description) && "mt-4", "space-y-4")}>{children}</div>
          </div>
        </div>
        <div className="flex items-center justify-end gap-2 border-t px-6 py-3">{footer}</div>
      </DialogPrimitive.Content>
    </DialogPrimitive.Portal>
  );
}
