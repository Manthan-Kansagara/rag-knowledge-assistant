import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import {
  askInConversationRequest,
  createConversationRequest,
  fetchConversationDetail,
  fetchConversations,
  submitFeedbackRequest,
} from "../api/conversations";
import type { FeedbackRating } from "../api/types";
import { useAuth } from "./useAuth";

export function useConversations() {
  const { token } = useAuth();
  return useQuery({
    queryKey: ["conversations"],
    queryFn: () => fetchConversations(token!, 50, 0),
    enabled: Boolean(token),
  });
}

export function useConversationDetail(conversationId: string | null) {
  const { token } = useAuth();
  return useQuery({
    queryKey: ["conversation", conversationId],
    queryFn: () => fetchConversationDetail(token!, conversationId!),
    enabled: Boolean(token && conversationId),
  });
}

export function useCreateConversation() {
  const { token } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (title?: string) => createConversationRequest(token!, title),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["conversations"] });
    },
  });
}

export function useAskQuestion() {
  const { token } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ conversationId, question }: { conversationId: string; question: string }) =>
      askInConversationRequest(token!, conversationId, question),
    onSuccess: (data) => {
      void queryClient.invalidateQueries({ queryKey: ["conversations"] });
      void queryClient.invalidateQueries({ queryKey: ["conversation", data.conversation.id] });
    },
  });
}

export function useSubmitFeedback(conversationId: string | null) {
  const { token } = useAuth();
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      messageId,
      rating,
      comment,
    }: {
      messageId: string;
      rating: FeedbackRating;
      comment?: string;
    }) => submitFeedbackRequest(token!, messageId, rating, comment),
    onSuccess: () => {
      if (conversationId) {
        void queryClient.invalidateQueries({ queryKey: ["conversation", conversationId] });
      }
    },
  });
}
