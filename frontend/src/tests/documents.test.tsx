import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import { AppRoutes } from "../App";
import type { DocumentItem } from "../api/types";
import { ToastProvider } from "../components/ToastProvider";
import { AuthProvider } from "../hooks/useAuth";

function jsonResponse(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Documents page", () => {
  it("lists documents, validates invalid uploads, uploads valid files, toggles visibility, and deletes", async () => {
    const user = userEvent.setup({ applyAccept: false });
    window.localStorage.setItem("rag_assistant_has_session", "1");

    let docs: DocumentItem[] = [
      {
        id: "doc-1",
        owner_id: "user-1",
        title: "Employee Handbook",
        original_filename: "handbook.pdf",
        file_type: "pdf",
        file_size: 2048,
        file_hash: "abc",
        status: "ready",
        error_message: null,
        visibility: "private",
        page_count: 4,
        created_at: "2026-12-12T10:00:00Z",
        updated_at: "2026-12-12T10:00:00Z",
      },
      {
        id: "doc-2",
        owner_id: "user-1",
        title: "Scanned Scan",
        original_filename: "scan.pdf",
        file_type: "pdf",
        file_size: 1024,
        file_hash: "def",
        status: "failed",
        error_message: "PDF contains no extractable text.",
        visibility: "private",
        page_count: 1,
        created_at: "2026-12-12T10:00:00Z",
        updated_at: "2026-12-12T10:00:00Z",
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
      if (url.includes("/api/v1/documents?") && method === "GET") {
        return jsonResponse({ items: docs, total: docs.length, limit: 20, offset: 0 });
      }
      if (url.endsWith("/api/v1/documents") && method === "POST") {
        const created: DocumentItem = {
          id: "doc-3",
          owner_id: "user-1",
          title: "notes",
          original_filename: "notes.txt",
          file_type: "txt",
          file_size: 12,
          file_hash: "ghi",
          status: "ready",
          error_message: null,
          visibility: "private",
          page_count: null,
          created_at: "2026-12-12T10:05:00Z",
          updated_at: "2026-12-12T10:05:00Z",
        };
        docs = [created, ...docs];
        return jsonResponse(created, 202);
      }
      if (url.endsWith("/api/v1/documents/doc-1") && method === "PATCH") {
        docs = docs.map((d) => (d.id === "doc-1" ? { ...d, visibility: "shared" } : d));
        return jsonResponse(docs.find((d) => d.id === "doc-1"));
      }
      if (url.endsWith("/api/v1/documents/doc-2") && method === "DELETE") {
        docs = docs.filter((d) => d.id !== "doc-2");
        return new Response(null, { status: 204 });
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
            <MemoryRouter initialEntries={["/documents"]}>
              <AppRoutes />
            </MemoryRouter>
          </AuthProvider>
        </ToastProvider>
      </QueryClientProvider>,
    );

    expect(await screen.findByText("Employee Handbook")).toBeInTheDocument();
    expect(screen.getByText("PDF contains no extractable text.")).toBeInTheDocument();

    // Reject disallowed file extension client-side.
    const fileInput = screen.getByLabelText(/file \(pdf, docx, txt, md/i);
    const badFile = new File(["binary"], "malware.exe", { type: "application/octet-stream" });
    await user.upload(fileInput, badFile);
    await user.click(screen.getByRole("button", { name: /upload document/i }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Supported formats are PDF, DOCX, TXT, and MD.",
    );

    // Upload valid .txt file.
    const goodFile = new File(["hello policy"], "notes.txt", { type: "text/plain" });
    await user.upload(fileInput, goodFile);
    await user.click(screen.getByRole("button", { name: /upload document/i }));
    expect(await screen.findByText("notes")).toBeInTheDocument();

    // Toggle visibility on Employee Handbook.
    await user.click(screen.getAllByRole("button", { name: /make shared/i })[1]);
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /make private/i })).toBeInTheDocument();
    });

    // Two-click delete on Scanned Scan.
    const deleteButtons = screen.getAllByRole("button", { name: /^delete$/i });
    await user.click(deleteButtons[2]);
    await user.click(screen.getByRole("button", { name: /confirm delete/i }));
    await waitFor(() => {
      expect(screen.queryByText("Scanned Scan")).not.toBeInTheDocument();
    });
  });
});
