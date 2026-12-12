import { useRef, useState, type FormEvent } from "react";

import { ApiError } from "../api/client";
import type { DocumentItem, DocumentStatus, DocumentVisibility } from "../api/types";
import { EmptyState } from "../components/EmptyState";
import { ErrorState } from "../components/ErrorState";
import { useToast } from "../components/ToastProvider";
import {
  AlertIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  FileTextIcon,
  GlobeIcon,
  LoaderIcon,
  LockIcon,
  TrashIcon,
  UploadIcon,
} from "../components/icons";
import { useAuth } from "../hooks/useAuth";
import {
  useDeleteDocument,
  useDocuments,
  useUpdateDocumentVisibility,
  useUploadDocument,
} from "../hooks/useDocuments";
import {
  ALLOWED_EXTENSIONS,
  MAX_UPLOAD_BYTES,
  cx,
  focusRing,
  formatBytes,
  formatDateTime,
} from "../lib/uiUtils";

const PAGE_SIZE = 20;

function StatusBadge({ status }: { status: DocumentStatus }) {
  if (status === "ready") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-medium text-emerald-700 ring-1 ring-inset ring-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:ring-emerald-800">
        Ready
      </span>
    );
  }
  if (status === "failed") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2.5 py-0.5 text-xs font-medium text-rose-700 ring-1 ring-inset ring-rose-200 dark:bg-rose-950/60 dark:text-rose-300 dark:ring-rose-800">
        Failed
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full bg-amber-50 px-2.5 py-0.5 text-xs font-medium text-amber-800 ring-1 ring-inset ring-amber-200 dark:bg-amber-950/60 dark:text-amber-300 dark:ring-amber-800">
      <LoaderIcon size={12} className="animate-spin" />
      Processing
    </span>
  );
}

export function DocumentsPage() {
  const { user, isAdmin } = useAuth();
  const { showToast } = useToast();
  const [offset, setOffset] = useState(0);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [visibility, setVisibility] = useState<DocumentVisibility>("private");
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const docsQuery = useDocuments(PAGE_SIZE, offset);
  const uploadMutation = useUploadDocument();
  const visibilityMutation = useUpdateDocumentVisibility();
  const deleteMutation = useDeleteDocument();

  const validateSelectedFile = (file: File | null): string | null => {
    if (!file) {
      return "Please select a PDF, DOCX, TXT, or MD file to upload.";
    }
    const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
    if (!ALLOWED_EXTENSIONS.includes(ext as (typeof ALLOWED_EXTENSIONS)[number])) {
      return "Supported formats are PDF, DOCX, TXT, and MD.";
    }
    if (file.size === 0) {
      return "The selected file is empty.";
    }
    if (file.size > MAX_UPLOAD_BYTES) {
      return "File exceeds the 10 MB maximum upload size.";
    }
    return null;
  };

  const handleUpload = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const clientErr = validateSelectedFile(selectedFile);
    if (clientErr) {
      setUploadError(clientErr);
      return;
    }

    setUploadError(null);
    try {
      await uploadMutation.mutateAsync({
        file: selectedFile!,
        visibility,
        title: title.trim() || undefined,
      });
      showToast("success", "Document uploaded. Indexing started.");
      setSelectedFile(null);
      setTitle("");
      if (fileInputRef.current) {
        fileInputRef.current.value = "";
      }
      setOffset(0);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "Upload failed. Please try again.";
      setUploadError(msg);
    }
  };

  const handleToggleVisibility = async (doc: DocumentItem) => {
    const nextVisibility: DocumentVisibility = doc.visibility === "private" ? "shared" : "private";
    try {
      await visibilityMutation.mutateAsync({
        documentId: doc.id,
        visibility: nextVisibility,
      });
      showToast("success", `Updated "${doc.title}" to ${nextVisibility}.`);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "Failed to update visibility.";
      showToast("error", msg);
    }
  };

  const handleDelete = async (doc: DocumentItem) => {
    if (confirmDeleteId !== doc.id) {
      setConfirmDeleteId(doc.id);
      return;
    }
    try {
      await deleteMutation.mutateAsync(doc.id);
      setConfirmDeleteId(null);
      showToast("success", `Deleted "${doc.title}".`);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "Failed to delete document.";
      showToast("error", msg);
    }
  };

  const total = docsQuery.data?.total ?? 0;
  const items = docsQuery.data?.items ?? [];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900 dark:text-white">
          Knowledge Documents
        </h1>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Upload PDF, DOCX, TXT, or Markdown files. Private documents are visible only to you;
          shared documents are searchable by all signed-in users.
        </p>
      </div>

      <section
        aria-labelledby="upload-heading"
        className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900 sm:p-6"
      >
        <h2 id="upload-heading" className="text-base font-semibold text-slate-900 dark:text-white">
          Upload a document
        </h2>

        {uploadError && (
          <div
            role="alert"
            className="mt-4 flex items-start gap-2.5 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-sm text-red-800 dark:border-red-900/70 dark:bg-red-950/60 dark:text-red-300"
          >
            <AlertIcon size={16} className="mt-0.5 shrink-0" />
            <span>{uploadError}</span>
          </div>
        )}

        <form onSubmit={(e) => void handleUpload(e)} className="mt-4 grid gap-4 sm:grid-cols-12">
          <div className="sm:col-span-5">
            <label
              htmlFor="doc-file"
              className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-slate-600 dark:text-slate-300"
            >
              File (PDF, DOCX, TXT, MD · max 10 MB)
            </label>
            <input
              ref={fileInputRef}
              id="doc-file"
              type="file"
              accept=".pdf,.docx,.txt,.md"
              onChange={(e) => {
                setSelectedFile(e.target.files?.[0] ?? null);
                setUploadError(null);
              }}
              className={cx(
                "block w-full rounded-xl border border-slate-300 bg-slate-50/70 px-3 py-2 text-sm text-slate-800 file:mr-3 file:rounded-lg file:border-0 file:bg-indigo-600 file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-white hover:file:bg-indigo-500 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200",
                focusRing,
              )}
            />
          </div>

          <div className="sm:col-span-4">
            <label
              htmlFor="doc-title"
              className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-slate-600 dark:text-slate-300"
            >
              Title (optional)
            </label>
            <input
              id="doc-title"
              type="text"
              maxLength={255}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Defaults to filename"
              className={cx(
                "block h-10 w-full rounded-xl border border-slate-300 bg-white px-3 text-sm text-slate-900 placeholder:text-slate-400 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100",
                focusRing,
              )}
            />
          </div>

          <div className="sm:col-span-3">
            <label
              htmlFor="doc-visibility"
              className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-slate-600 dark:text-slate-300"
            >
              Visibility
            </label>
            <select
              id="doc-visibility"
              value={visibility}
              onChange={(e) => setVisibility(e.target.value as DocumentVisibility)}
              className={cx(
                "block h-10 w-full rounded-xl border border-slate-300 bg-white px-3 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100",
                focusRing,
              )}
            >
              <option value="private">Private (only me)</option>
              <option value="shared">Shared (all users)</option>
            </select>
          </div>

          <div className="flex items-center justify-end sm:col-span-12">
            <button
              type="submit"
              disabled={uploadMutation.isPending}
              className={cx(
                "inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2 text-sm font-semibold text-white shadow-sm transition-colors hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-60",
                focusRing,
              )}
            >
              {uploadMutation.isPending ? (
                <>
                  <LoaderIcon size={16} className="animate-spin" />
                  Uploading...
                </>
              ) : (
                <>
                  <UploadIcon size={16} />
                  Upload document
                </>
              )}
            </button>
          </div>
        </form>
      </section>

      <section
        aria-labelledby="library-heading"
        className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm dark:border-slate-800 dark:bg-slate-900"
      >
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4 dark:border-slate-800">
          <h2
            id="library-heading"
            className="text-base font-semibold text-slate-900 dark:text-white"
          >
            Indexed Library ({total})
          </h2>
        </div>

        {docsQuery.isLoading ? (
          <div className="space-y-3 p-6" role="status">
            <div className="h-12 animate-pulse rounded-xl bg-slate-100 dark:bg-slate-800" />
            <div className="h-12 animate-pulse rounded-xl bg-slate-100 dark:bg-slate-800" />
          </div>
        ) : docsQuery.isError ? (
          <ErrorState
            title="Could not load documents"
            description={
              docsQuery.error instanceof ApiError
                ? docsQuery.error.message
                : "Please check your connection and retry."
            }
            onRetry={() => void docsQuery.refetch()}
          />
        ) : items.length === 0 ? (
          <EmptyState
            title="No documents yet"
            description="Upload a PDF, DOCX, TXT, or Markdown file above to start asking questions."
          />
        ) : (
          <ul className="divide-y divide-slate-200 dark:divide-slate-800">
            {items.map((doc) => {
              const canModify = isAdmin || doc.owner_id === user?.id;
              return (
                <li
                  key={doc.id}
                  className="flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <FileTextIcon
                        size={16}
                        className="shrink-0 text-indigo-600 dark:text-indigo-400"
                      />
                      <span className="truncate font-semibold text-slate-900 dark:text-slate-100">
                        {doc.title}
                      </span>
                      <StatusBadge status={doc.status} />
                      <span className="inline-flex items-center gap-1 rounded-md bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                        {doc.visibility === "shared" ? (
                          <GlobeIcon size={12} />
                        ) : (
                          <LockIcon size={12} />
                        )}
                        {doc.visibility === "shared" ? "Shared" : "Private"}
                      </span>
                    </div>

                    <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                      {doc.original_filename} · {doc.file_type.toUpperCase()} ·{" "}
                      {formatBytes(doc.file_size)}
                      {doc.page_count !== null ? ` · ${doc.page_count} pages` : ""} · Added{" "}
                      {formatDateTime(doc.created_at)}
                    </p>

                    {doc.status === "failed" && doc.error_message && (
                      <p className="mt-1.5 text-xs text-rose-700 dark:text-rose-400">
                        {doc.error_message}
                      </p>
                    )}
                  </div>

                  {canModify && (
                    <div className="flex shrink-0 items-center gap-2">
                      <button
                        type="button"
                        disabled={visibilityMutation.isPending}
                        onClick={() => void handleToggleVisibility(doc)}
                        className={cx(
                          "rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700",
                          focusRing,
                        )}
                      >
                        Make {doc.visibility === "private" ? "shared" : "private"}
                      </button>
                      <button
                        type="button"
                        disabled={deleteMutation.isPending}
                        onClick={() => void handleDelete(doc)}
                        className={cx(
                          "inline-flex items-center gap-1 rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors disabled:opacity-50",
                          confirmDeleteId === doc.id
                            ? "border-rose-500 bg-rose-600 text-white hover:bg-rose-500"
                            : "border-slate-300 bg-white text-rose-700 hover:bg-rose-50 dark:border-slate-700 dark:bg-slate-800 dark:text-rose-400 dark:hover:bg-rose-950/40",
                          focusRing,
                        )}
                      >
                        <TrashIcon size={13} />
                        {confirmDeleteId === doc.id ? "Confirm delete" : "Delete"}
                      </button>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}

        {total > PAGE_SIZE && (
          <div className="flex items-center justify-between border-t border-slate-200 px-5 py-3 text-xs text-slate-600 dark:border-slate-800 dark:text-slate-400">
            <span>
              Showing {offset + 1}–{Math.min(offset + PAGE_SIZE, total)} of {total}
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={offset === 0}
                onClick={() => setOffset((prev) => Math.max(0, prev - PAGE_SIZE))}
                className={cx(
                  "inline-flex items-center gap-1 rounded-lg border border-slate-300 px-2.5 py-1 disabled:opacity-40 dark:border-slate-700",
                  focusRing,
                )}
              >
                <ChevronLeftIcon size={14} />
                Prev
              </button>
              <button
                type="button"
                disabled={offset + PAGE_SIZE >= total}
                onClick={() => setOffset((prev) => prev + PAGE_SIZE)}
                className={cx(
                  "inline-flex items-center gap-1 rounded-lg border border-slate-300 px-2.5 py-1 disabled:opacity-40 dark:border-slate-700",
                  focusRing,
                )}
              >
                Next
                <ChevronRightIcon size={14} />
              </button>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
