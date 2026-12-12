import { apiRequest } from "./client";
import type { DocumentItem, DocumentVisibility, PaginatedResponse } from "./types";

export function fetchDocuments(
  token: string,
  limit = 20,
  offset = 0,
): Promise<PaginatedResponse<DocumentItem>> {
  return apiRequest<PaginatedResponse<DocumentItem>>(
    `/api/v1/documents?limit=${limit}&offset=${offset}`,
    {
      method: "GET",
      token,
    },
  );
}

export function uploadDocumentRequest(
  token: string,
  input: { file: File; visibility: DocumentVisibility; title?: string },
): Promise<DocumentItem> {
  const formData = new FormData();
  formData.append("file", input.file);
  formData.append("visibility", input.visibility);
  if (input.title && input.title.trim()) {
    formData.append("title", input.title.trim());
  }
  return apiRequest<DocumentItem>("/api/v1/documents", {
    method: "POST",
    formData,
    token,
  });
}

export function updateDocumentVisibilityRequest(
  token: string,
  documentId: string,
  visibility: DocumentVisibility,
): Promise<DocumentItem> {
  return apiRequest<DocumentItem>(`/api/v1/documents/${documentId}`, {
    method: "PATCH",
    body: { visibility },
    token,
  });
}

export function deleteDocumentRequest(token: string, documentId: string): Promise<void> {
  return apiRequest<void>(`/api/v1/documents/${documentId}`, {
    method: "DELETE",
    token,
  });
}
