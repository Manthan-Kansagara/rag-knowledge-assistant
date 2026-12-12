import { cx, initials } from "../lib/uiUtils";

const SIZES = {
  xs: "size-5 text-[10px]",
  sm: "size-6 text-[11px]",
  md: "size-8 text-xs",
} as const;

export interface AvatarProps {
  name: string | null | undefined;
  size?: keyof typeof SIZES;
  className?: string;
  decorative?: boolean;
}

export function Avatar({ name, size = "sm", className, decorative = false }: AvatarProps) {
  const label = name ?? "User";
  return (
    <span
      role={decorative ? undefined : "img"}
      aria-label={decorative ? undefined : label}
      aria-hidden={decorative ? true : undefined}
      className={cx(
        "inline-flex shrink-0 select-none items-center justify-center rounded-full font-semibold",
        "bg-indigo-50 text-indigo-700 ring-1 ring-inset ring-indigo-200 dark:bg-indigo-950/70 dark:text-indigo-300 dark:ring-indigo-800/80",
        SIZES[size],
        className,
      )}
    >
      {name ? initials(name) : "?"}
    </span>
  );
}
