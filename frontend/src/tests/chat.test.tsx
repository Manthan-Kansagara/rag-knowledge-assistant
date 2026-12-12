import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import { AppRoutes } from "../App";
import type { MessageItem } from "../api/types";
import { ToastProvider } from "../components/ToastProvider";
import { AuthProvider } from "../hooks/useAuth";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Chat page, citations, abstention, and feedback", () => {
  it("asks questions, expands citations, shows abstention state, and submits feedback", async () => {
    const user = userEvent.setup();
    window.localStorage.setItem("rag_assistant_has_session", "1");

    const conversations = [
      {
        id: "conv-1",
        user_id: "user-1",
        title: "Travel rules",
        created_at: "2026-12-12T10:00:00Z",
        updated_at: "2026-12-12T10:00:00Z",
      },
    ];

    let messages: MessageItem[] = [
      {
        id: "m-1",
        conversation_id: "conv-1",
        role: "user",
        content: "What is the meal allowance?",
        citations: [],
        closest_sources: [],
        abstained: false,
        latency_ms: null,
        user_feedback: null,
        created_at: "2026-12-12T10:00:00Z",
      },
      {
        id: "m-2",
        conversation_id: "conv-1",
        role: "assistant",
        content: "Meals are reimbursed up to $65 per day [1].",
        citations: [
          {
            index: 1,
            chunk_id: "chunk-1",
            document_id: "doc-1",
            document_title: "Travel Policy",
            page_number: 2,
            snippet: "Employees traveling for business are reimbursed up to $65 per day for meals.",
            score: 0.912,
          },
        ],
        closest_sources: [],
        abstained: false,
        latency_ms: 145,
        user_feedback: null,
        created_at: "2026-12-12T10:00:01Z",
      },
    ];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/v1/auth/refresh")) {
        return jsonResponse({ access_token: "test-jwt", token_type: "bearer" });
      }
      if (url.endsWith("/api/v1/auth/me")) {
        return jsonResponse({
          id: "user-1",
          email: "priya@example.com",
          full_name: "Priya Sharma",
          role: "user",
          is_active: true,
          created_at: "2026-12-12T00:00:00Z",
          updated_at: "2026-12-12T00:00:00Z",
        });
      }
      if (url.includes("/api/v1/conversations?") && method === "GET") {
        return jsonResponse({ items: conversations, total: 1, limit: 50, offset: 0 });
      }
      if (url.endsWith("/api/v1/conversations/conv-1") && method === "GET") {
        return jsonResponse({ ...conversations[0], messages });
      }
      if (url.endsWith("/api/v1/conversations/conv-1/messages") && method === "POST") {
        const body = JSON.parse(String(init?.body)) as { question: string };
        const userTurn: MessageItem = {
          id: "m-3",
          conversation_id: "conv-1",
          role: "user",
          content: body.question,
          citations: [],
          closest_sources: [],
          abstained: false,
          latency_ms: null,
          user_feedback: null,
          created_at: "2026-12-12T10:02:00Z",
        };
        const assistantTurn: MessageItem = {
          id: "m-4",
          conversation_id: "conv-1",
          role: "assistant",
          content: "I could not find an answer to that question in the accessible documents.",
          citations: [],
          closest_sources: [
            {
              index: 1,
              chunk_id: "chunk-2",
              document_id: "doc-1",
              document_title: "Travel Policy",
              page_number: 1,
              snippet: "Hotel caps apply to corporate trips.",
              score: 0.21,
            },
          ],
          abstained: true,
          latency_ms: 42,
          user_feedback: null,
          created_at: "2026-12-12T10:02:01Z",
        };
        messages = [...messages, userTurn, assistantTurn];
        return jsonResponse(
          {
            conversation: conversations[0],
            user_message: userTurn,
            assistant_message: assistantTurn,
          },
          201,
        );
      }
      if (url.endsWith("/api/v1/messages/m-2/feedback") && method === "POST") {
        messages = messages.map((m) => (m.id === "m-2" ? { ...m, user_feedback: "up" } : m));
        return jsonResponse({
          id: "fb-1",
          message_id: "m-2",
          user_id: "user-1",
          rating: "up",
          comment: null,
          created_at: "2026-12-12T10:01:00Z",
          updated_at: "2026-12-12T10:01:00Z",
        });
      }
      return jsonResponse({ error: { code: "NOT_FOUND", message: "Not found" } }, 404);
    });

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <ToastProvider>
          <AuthProvider>
            <MemoryRouter initialEntries={["/chat"]}>
              <AppRoutes />
            </MemoryRouter>
          </AuthProvider>
        </ToastProvider>
      </QueryClientProvider>,
    );

    expect(await screen.findByText(/reimbursed up to \$65 per day/i)).toBeInTheDocument();

    // Expand citation chip [1] Travel Policy p. 2.
    await user.click(screen.getByRole("button", { name: /travel policy/i }));
    expect(
      screen.getByText(
        /Employees traveling for business are reimbursed up to \$65 per day for meals/i,
      ),
    ).toBeInTheDocument();

    // Submit thumbs up feedback.
    const thumbsUp = screen.getByRole("button", { name: /thumbs up/i });
    await user.click(thumbsUp);
    await waitFor(() => {
      expect(thumbsUp).toHaveAttribute("aria-pressed", "true");
    });

    // Ask an unanswerable question -> shows abstention badge + closest sources checked.
    await user.type(
      screen.getByLabelText(/ask a question about your documents/i),
      "What is the CEO salary?",
    );
    await user.click(screen.getByRole("button", { name: /^ask$/i }));

    expect(await screen.findByText(/not found in your documents/i)).toBeInTheDocument();
    expect(screen.getByText(/closest sources checked/i)).toBeInTheDocument();
  });
});
