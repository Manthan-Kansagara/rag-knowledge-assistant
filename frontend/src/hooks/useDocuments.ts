import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  deleteDocumentRequest,
  fetchDocuments,
  updateDocumentVisibilityRequest,
  uploadDocumentRequest,
} from "../api/documents";
import type { DocumentVisibility } from "../api/types";
import { useAuth } from "./useAuth";

export function useDocuments(limit = 20, offset = 0) {
  const { token } = useAuth();
  return useQuery({
    queryKey: ["documents", limit, offset],
    queryFn: () => fetchDocuments(token!, limit, offset),
    enabled: Boolean(token),
    refetchInterval: (query) => {
      const hasProcessing = query.state.data?.items.some((doc) => doc.status === "processing");
      return hasProcessing ? 2000 : false;
    },
  });
}

export function useUploadDocument() {
  const { token } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (input: { file: File; visibility: DocumentVisibility; title?: string }) =>
      uploadDocumentRequest(token!, input),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["documents"] });
    },
  });
}

export function useUpdateDocumentVisibility() {
  const { token } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      documentId,
      visibility,
    }: {
      documentId: string;
      visibility: DocumentVisibility;
    }) => updateDocumentVisibilityRequest(token!, documentId, visibility),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["documents"] });
    },
  });
}

export function useDeleteDocument() {
  const { token } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (documentId: string) => deleteDocumentRequest(token!, documentId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["documents"] });
    },
  });
}
