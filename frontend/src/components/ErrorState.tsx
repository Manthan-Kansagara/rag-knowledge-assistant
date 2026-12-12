import { cx, focusRing } from "../lib/uiUtils";
import { AlertIcon, RefreshIcon } from "./icons";

export interface ErrorStateProps {
  title?: string;
  description?: string;
  onRetry?: () => void;
}

export function ErrorState({
  title = "Couldn't load data",
  description = "Something went wrong while fetching data. Check your connection and try again.",
  onRetry,
}: ErrorStateProps) {
  return (
    <div role="alert" className="flex flex-col items-center px-6 py-12 text-center">
      <div className="mb-4 flex size-11 items-center justify-center rounded-xl border border-red-200 bg-red-50 text-red-600 dark:border-red-900/70 dark:bg-red-950/60 dark:text-red-400">
        <AlertIcon size={20} />
      </div>
      <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100">{title}</h2>
      <p className="mt-1 max-w-sm text-pretty text-sm leading-relaxed text-slate-600 dark:text-slate-400">
        {description}
      </p>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className={cx(
            "mt-5 inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-800 shadow-sm transition-colors hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700",
            focusRing,
          )}
        >
          <RefreshIcon size={14} />
          Retry
        </button>
      )}
    </div>
  );
}
