import { useTheme } from "../hooks/useTheme";
import { cx, focusRing } from "../lib/uiUtils";
import { MoonIcon, SunIcon } from "./icons";

export function ThemeToggle({ className }: { className?: string }) {
  const { isDark, toggleTheme } = useTheme();

  return (
    <button
      type="button"
      onClick={toggleTheme}
      aria-label={isDark ? "Switch to light mode" : "Switch to night mode"}
      aria-pressed={isDark}
      className={cx(
        "inline-flex h-8 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 text-xs font-medium text-slate-700 shadow-sm transition-colors hover:bg-slate-100 hover:text-slate-900 dark:border-slate-700 dark:bg-slate-800/90 dark:text-slate-200 dark:hover:bg-slate-800 dark:hover:text-white",
        focusRing,
        className,
      )}
    >
      {isDark ? (
        <SunIcon size={14} className="text-amber-400" />
      ) : (
        <MoonIcon size={14} className="text-indigo-600" />
      )}
      <span>{isDark ? "Light" : "Night"}</span>
    </button>
  );
}
