"use client";
import { cloneElement, useId, type ButtonHTMLAttributes, type ElementType, type HTMLAttributes, type ReactElement, type ReactNode } from "react";
import { cn } from "@/lib/utils";
import { Icon, type IconName } from "./icons";

export const focusRing = "focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent";

/** Hover + keyboard-focus tooltip. The child gets aria-describedby, so screen readers hear it too. */
export function Tooltip({ label, side = "top", children }: { label: string; side?: "top" | "right"; children: ReactElement<{ "aria-describedby"?: string }> }) {
  const id = useId();
  return (
    <span className="ds-tip" data-side={side}>
      {cloneElement(children, { "aria-describedby": id })}
      <span role="tooltip" id={id}>{label}</span>
    </span>
  );
}

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "link"; icon?: IconName };
type IconButtonProps = Omit<ButtonHTMLAttributes<HTMLButtonElement>, "aria-label"> & { icon: IconName; "aria-label": string };

const BTN = "m-press inline-flex min-h-10 items-center justify-center gap-2 rounded-btn text-body disabled:cursor-not-allowed " + focusRing;
const VARIANT = {
  primary: "bg-accent px-4 font-semibold text-on-accent hover:brightness-110 disabled:bg-panel2 disabled:text-muted disabled:hover:brightness-100",
  secondary: "border border-line2 bg-card px-4 font-medium text-ink hover:bg-panel2 disabled:bg-panel2 disabled:text-muted",
  link: "px-1.5 font-medium text-accent-text underline-offset-[3px] hover:underline disabled:text-muted",
};

export function Button({ variant = "secondary", icon, className, children, type = "button", ...rest }: ButtonProps) {
  return (
    <button type={type} className={cn(BTN, VARIANT[variant], className)} {...rest}>
      {icon && <Icon name={icon} size={16} />}
      {children}
    </button>
  );
}

/** Icon-only: aria-label is required by the type. 40 px target. */
export function IconButton({ icon, className, type = "button", ...rest }: IconButtonProps) {
  return (
    <button type={type} className={cn(BTN, "h-10 w-10 border border-line bg-card text-ink hover:bg-panel2", className)} {...rest}>
      <Icon name={icon} size={16} />
    </button>
  );
}

export function Card({ as: As = "div", emphasis, className, ...rest }: { as?: ElementType; emphasis?: "accent" | "hero" } & HTMLAttributes<HTMLElement>) {
  return (
    <As
      className={cn("rounded-card border border-line bg-card shadow-ds-sm", emphasis === "accent" && "border-accent", emphasis === "hero" && "border-accent bg-[linear-gradient(180deg,var(--accent-soft),transparent_55%)]", className)}
      {...rest}
    />
  );
}

export function Switch({ checked, onChange, label, disabled }: { checked: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean }) {
  return (
    <button type="button" role="switch" aria-checked={checked} aria-label={label} disabled={disabled} onClick={() => onChange(!checked)}
      className={cn("relative inline-block h-6 w-[42px] flex-none rounded-full transition-colors disabled:opacity-50 after:absolute after:-inset-2 after:content-['']", checked ? "bg-accent" : "bg-line2", focusRing)}>
      <span className={cn("absolute top-[3px] h-[18px] w-[18px] rounded-full bg-white shadow-ds-sm transition-[left] duration-150", checked ? "left-[21px]" : "left-[3px]")} />
    </button>
  );
}

// Status = icon + word + colour, always together. Only the icon is tinted; the word stays in text colour (AA in both themes).
export const STATUS = {
  idea: { label: "Idea", icon: "idea", tint: "text-muted" },
  draft: { label: "Draft", icon: "draft", tint: "text-muted" },
  approval: { label: "Needs approval", icon: "approval", tint: "text-accent-text" },
  scheduled: { label: "Scheduled", icon: "scheduled", tint: "text-accent-text" },
  uploaded: { label: "Uploaded · private", icon: "uploaded", tint: "text-accent-text" },
  published: { label: "Published", icon: "published", tint: "text-good" },
  fix: { label: "Needs a fix", icon: "warning", tint: "text-warn" },
} as const satisfies Record<string, { label: string; icon: IconName; tint: string }>;
export type StatusKey = keyof typeof STATUS;

export function StatusPill({ status, className }: { status: StatusKey; className?: string }) {
  const s = STATUS[status];
  return (
    <span className={cn("inline-flex items-center gap-1.5 whitespace-nowrap rounded-full bg-panel2 px-2.5 py-1 text-meta text-ink", className)}>
      <Icon name={s.icon} size={14} className={s.tint} />
      {s.label}
    </span>
  );
}

export function PageTitle({ icon, title, children }: { icon: IconName; title: string; children?: ReactNode }) {
  return (
    <div className="flex items-center gap-3">
      <span className="flex h-9 w-9 items-center justify-center rounded-btn bg-accent-soft text-accent-text"><Icon name={icon} size={18} /></span>
      <div><h1 className="text-page text-ink">{title}</h1>{children && <p className="text-body text-muted">{children}</p>}</div>
    </div>
  );
}
