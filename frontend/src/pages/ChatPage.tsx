import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { ApiError } from "../api/client";
import type { FeedbackRating, MessageItem } from "../api/types";
import { CitationChips } from "../components/CitationChips";
import { EmptyState } from "../components/EmptyState";
import { ErrorState } from "../components/ErrorState";
import { useToast } from "../components/ToastProvider";
import {
  AlertIcon,
  LoaderIcon,
  MessageIcon,
  PlusIcon,
  SendIcon,
  ThumbsDownIcon,
  ThumbsUpIcon,
} from "../components/icons";
import {
  useAskQuestion,
  useConversationDetail,
  useConversations,
  useCreateConversation,
  useSubmitFeedback,
} from "../hooks/useConversations";
import { cx, focusRing, formatDateTime } from "../lib/uiUtils";

function AssistantMessageCard({
  message,
  onRate,
  isRating,
}: {
  message: MessageItem;
  onRate: (messageId: string, rating: FeedbackRating) => void;
  isRating: boolean;
}) {
  return (
    <div className="max-w-3xl rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900 sm:p-5">
      {message.abstained ? (
        <div>
          <div className="mb-2 inline-flex items-center gap-1.5 rounded-full bg-amber-50 px-2.5 py-0.5 text-xs font-semibold text-amber-800 ring-1 ring-inset ring-amber-200 dark:bg-amber-950/60 dark:text-amber-300 dark:ring-amber-800">
            <AlertIcon size={12} />
            Not found in your documents
          </div>
          <p className="whitespace-pre-wrap text-sm leading-relaxed text-slate-700 dark:text-slate-300">
            {message.content}
          </p>
          <CitationChips
            citations={message.closest_sources}
            label="Closest sources checked"
            tone="muted"
          />
        </div>
      ) : (
        <div>
          <p className="whitespace-pre-wrap text-sm leading-relaxed text-slate-900 dark:text-slate-100">
            {message.content}
          </p>
          <CitationChips citations={message.citations} label="Sources" />
        </div>
      )}

      <div className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-2.5 text-xs text-slate-500 dark:border-slate-800 dark:text-slate-400">
        <span>
          {message.latency_ms !== null ? `Answered in ${message.latency_ms} ms` : "Assistant"}
        </span>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            disabled={isRating}
            aria-label="Thumbs up"
            aria-pressed={message.user_feedback === "up"}
            onClick={() => onRate(message.id, "up")}
            className={cx(
              "inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-xs font-medium transition-colors",
              message.user_feedback === "up"
                ? "border-emerald-300 bg-emerald-50 text-emerald-700 dark:border-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"
                : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300",
              focusRing,
            )}
          >
            <ThumbsUpIcon size={13} />
            Helpful
          </button>
          <button
            type="button"
            disabled={isRating}
            aria-label="Thumbs down"
            aria-pressed={message.user_feedback === "down"}
            onClick={() => onRate(message.id, "down")}
            className={cx(
              "inline-flex items-center gap-1 rounded-lg border px-2 py-1 text-xs font-medium transition-colors",
              message.user_feedback === "down"
                ? "border-rose-300 bg-rose-50 text-rose-700 dark:border-rose-700 dark:bg-rose-950/60 dark:text-rose-300"
                : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300",
              focusRing,
            )}
          >
            <ThumbsDownIcon size={13} />
            Not helpful
          </button>
        </div>
      </div>
    </div>
  );
}

export function ChatPage() {
  const { showToast } = useToast();
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [question, setQuestion] = useState("");
  const [askError, setAskError] = useState<string | null>(null);

  const convosQuery = useConversations();
  const conversations = convosQuery.data?.items ?? [];
  const activeId = selectedId ?? conversations[0]?.id ?? null;

  const detailQuery = useConversationDetail(activeId);
  const createConvo = useCreateConversation();
  const askMutation = useAskQuestion();
  const feedbackMutation = useSubmitFeedback(activeId);

  const handleNewChat = async () => {
    setAskError(null);
    try {
      const created = await createConvo.mutateAsync(undefined);
      setSelectedId(created.id);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "Could not create conversation.";
      showToast("error", msg);
    }
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmed = question.trim();
    if (!trimmed) {
      setAskError("Please enter a question.");
      return;
    }

    setAskError(null);
    try {
      let targetId = activeId;
      if (!targetId) {
        const created = await createConvo.mutateAsync(undefined);
        targetId = created.id;
        setSelectedId(created.id);
      }
      await askMutation.mutateAsync({ conversationId: targetId, question: trimmed });
      setQuestion("");
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.message
          : "Unable to get an answer right now. Please try again.";
      setAskError(msg);
    }
  };

  const handleRate = async (messageId: string, rating: FeedbackRating) => {
    try {
      await feedbackMutation.mutateAsync({ messageId, rating });
      showToast("success", "Feedback saved.");
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "Could not save feedback.";
      showToast("error", msg);
    }
  };

  const messages = detailQuery.data?.messages ?? [];
  const isBusy = createConvo.isPending || askMutation.isPending;

  return (
    <div className="grid gap-6 lg:grid-cols-12">
      <aside className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900 lg:col-span-4 xl:col-span-3">
        <div className="flex items-center justify-between gap-2 pb-3">
          <h1 className="text-base font-semibold text-slate-900 dark:text-white">Conversations</h1>
          <button
            type="button"
            disabled={createConvo.isPending}
            onClick={() => void handleNewChat()}
            className={cx(
              "inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-indigo-500 disabled:opacity-60",
              focusRing,
            )}
          >
            <PlusIcon size={14} />
            New chat
          </button>
        </div>

        {convosQuery.isLoading ? (
          <div className="space-y-2 py-2" role="status">
            <div className="h-10 animate-pulse rounded-lg bg-slate-100 dark:bg-slate-800" />
            <div className="h-10 animate-pulse rounded-lg bg-slate-100 dark:bg-slate-800" />
          </div>
        ) : convosQuery.isError ? (
          <ErrorState title="Couldn't load chats" onRetry={() => void convosQuery.refetch()} />
        ) : conversations.length === 0 ? (
          <p className="py-6 text-center text-xs text-slate-500 dark:text-slate-400">
            No conversations yet. Ask a question to start one.
          </p>
        ) : (
          <ul className="space-y-1">
            {conversations.map((convo) => {
              const isSelected = convo.id === activeId;
              return (
                <li key={convo.id}>
                  <button
                    type="button"
                    onClick={() => {
                      setSelectedId(convo.id);
                      setAskError(null);
                    }}
                    className={cx(
                      "w-full rounded-xl px-3 py-2.5 text-left transition-colors",
                      isSelected
                        ? "bg-indigo-50 text-indigo-950 ring-1 ring-indigo-200 dark:bg-indigo-950/60 dark:text-indigo-100 dark:ring-indigo-700"
                        : "text-slate-700 hover:bg-slate-50 dark:text-slate-300 dark:hover:bg-slate-800/70",
                      focusRing,
                    )}
                  >
                    <p className="truncate text-sm font-medium">{convo.title}</p>
                    <p className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
                      {formatDateTime(convo.updated_at)}
                    </p>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </aside>

      <section
        aria-label="Conversation thread"
        className="flex min-h-[65vh] flex-col rounded-2xl border border-slate-200 bg-white/80 shadow-sm dark:border-slate-800 dark:bg-slate-900/70 lg:col-span-8 xl:col-span-9"
      >
        <div className="flex-1 space-y-4 overflow-y-auto p-4 sm:p-6">
          {activeId && detailQuery.isLoading ? (
            <div className="space-y-3" role="status">
              <div className="h-16 animate-pulse rounded-2xl bg-slate-100 dark:bg-slate-800" />
              <div className="h-24 animate-pulse rounded-2xl bg-slate-100 dark:bg-slate-800" />
            </div>
          ) : activeId && detailQuery.isError ? (
            <ErrorState
              title="Couldn't load conversation"
              onRetry={() => void detailQuery.refetch()}
            />
          ) : messages.length === 0 ? (
            <EmptyState
              icon={<MessageIcon size={20} />}
              title="Ask anything about your documents"
              description={
                <>
                  Make sure your files are{" "}
                  <Link
                    to="/documents"
                    className="font-semibold text-indigo-600 underline dark:text-indigo-400"
                  >
                    uploaded and Ready
                  </Link>
                  , then ask a question below.
                </>
              }
            />
          ) : (
            messages.map((msg) =>
              msg.role === "user" ? (
                <div key={msg.id} className="flex justify-end">
                  <div className="max-w-xl rounded-2xl bg-indigo-600 px-4 py-3 text-sm text-white shadow-sm">
                    <p className="whitespace-pre-wrap">{msg.content}</p>
                  </div>
                </div>
              ) : (
                <AssistantMessageCard
                  key={msg.id}
                  message={msg}
                  onRate={(id, rating) => void handleRate(id, rating)}
                  isRating={feedbackMutation.isPending}
                />
              ),
            )
          )}

          {isBusy && (
            <div
              role="status"
              className="inline-flex items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs font-medium text-slate-600 shadow-sm dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300"
            >
              <LoaderIcon size={14} className="animate-spin text-indigo-600" />
              Searching documents and drafting answer...
            </div>
          )}
        </div>

        <form
          onSubmit={(e) => void handleSubmit(e)}
          className="border-t border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900 sm:rounded-b-2xl"
        >
          {askError && (
            <div
              role="alert"
              className="mb-3 flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800 dark:border-red-900/70 dark:bg-red-950/60 dark:text-red-300"
            >
              <AlertIcon size={14} className="mt-0.5 shrink-0" />
              <span>{askError}</span>
            </div>
          )}

          <div className="flex flex-col gap-2.5 sm:flex-row sm:items-end">
            <div className="flex-1">
              <label htmlFor="chat-question" className="sr-only">
                Ask a question about your documents
              </label>
              <textarea
                id="chat-question"
                rows={2}
                maxLength={2000}
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="Ask a question about your uploaded documents..."
                className="block w-full resize-none rounded-xl border border-slate-300 bg-slate-50/70 px-3.5 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 transition-colors focus:border-indigo-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-500/20 dark:border-slate-700 dark:bg-slate-800/80 dark:text-slate-100 dark:placeholder:text-slate-400 dark:focus:border-indigo-400 dark:focus:bg-slate-800 dark:focus:ring-indigo-400/20"
              />
            </div>
            <button
              type="submit"
              disabled={isBusy}
              className={cx(
                "inline-flex h-10 shrink-0 items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 text-sm font-semibold text-white shadow-sm transition-colors hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-60",
                focusRing,
              )}
            >
              <SendIcon size={15} />
              Ask
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}
