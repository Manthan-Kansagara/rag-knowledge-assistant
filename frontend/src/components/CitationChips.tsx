import { useState } from "react";

import type { CitationItem } from "../api/types";
import { cx, focusRing } from "../lib/uiUtils";
import { ChevronDownIcon, FileTextIcon } from "./icons";

export interface CitationChipsProps {
  citations: CitationItem[];
  label: string;
  tone?: "default" | "muted";
}

export function CitationChips({ citations, label, tone = "default" }: CitationChipsProps) {
  const [expandedId, setExpandedId] = useState<string | null>(null);

  if (citations.length === 0) {
    return null;
  }

  return (
    <div className="mt-3 border-t border-slate-200/80 pt-3 dark:border-slate-800">
      <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
        {label}
      </p>
      <div className="flex flex-wrap gap-2">
        {citations.map((citation) => {
          const itemKey = `${citation.index}-${citation.chunk_id}`;
          const isOpen = expandedId === itemKey;
          return (
            <button
              key={itemKey}
              type="button"
              aria-expanded={isOpen}
              onClick={() => setExpandedId(isOpen ? null : itemKey)}
              className={cx(
                "inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-medium transition-colors",
                tone === "muted"
                  ? "border-amber-200 bg-amber-50/70 text-amber-900 hover:bg-amber-100/70 dark:border-amber-900/60 dark:bg-amber-950/40 dark:text-amber-200"
                  : isOpen
                    ? "border-indigo-300 bg-indigo-50 text-indigo-900 dark:border-indigo-500/60 dark:bg-indigo-950/70 dark:text-indigo-200"
                    : "border-slate-200 bg-slate-50 text-slate-700 hover:border-indigo-200 hover:bg-indigo-50/40 dark:border-slate-700 dark:bg-slate-800/80 dark:text-slate-200 dark:hover:border-indigo-500/50",
                focusRing,
              )}
            >
              <FileTextIcon size={13} className="shrink-0 opacity-75" />
              <span className="font-semibold">[{citation.index}]</span>
              <span className="max-w-[14rem] truncate">{citation.document_title}</span>
              {citation.page_number !== null && (
                <span className="text-[11px] opacity-75">p. {citation.page_number}</span>
              )}
              <ChevronDownIcon
                size={12}
                className={cx("transition-transform", isOpen && "rotate-180")}
              />
            </button>
          );
        })}
      </div>

      {citations.map((citation) => {
        const itemKey = `${citation.index}-${citation.chunk_id}`;
        if (expandedId !== itemKey) {
          return null;
        }
        return (
          <div
            key={`${itemKey}-panel`}
            className="mt-2.5 rounded-xl border border-slate-200 bg-slate-50/90 p-3 text-xs leading-relaxed text-slate-700 dark:border-slate-700 dark:bg-slate-950/70 dark:text-slate-300"
          >
            <div className="mb-1 flex flex-wrap items-center justify-between gap-2 text-[11px] font-semibold text-slate-500 dark:text-slate-400">
              <span>
                [{citation.index}] {citation.document_title}
                {citation.page_number !== null ? ` · Page ${citation.page_number}` : ""}
              </span>
              <span>Score: {citation.score.toFixed(3)}</span>
            </div>
            <p className="whitespace-pre-wrap">{citation.snippet}</p>
          </div>
        );
      })}
    </div>
  );
}
