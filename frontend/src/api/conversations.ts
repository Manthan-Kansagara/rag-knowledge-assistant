import { apiRequest } from "./client";
import type {
  AskQuestionResponse,
  ConversationDetailResponse,
  ConversationItem,
  FeedbackRating,
  FeedbackResponse,
  PaginatedResponse,
} from "./types";

export function fetchConversations(
  token: string,
  limit = 50,
  offset = 0,
): Promise<PaginatedResponse<ConversationItem>> {
  return apiRequest<PaginatedResponse<ConversationItem>>(
    `/api/v1/conversations?limit=${limit}&offset=${offset}`,
    {
      method: "GET",
      token,
    },
  );
}

export function createConversationRequest(
  token: string,
  title?: string,
): Promise<ConversationItem> {
  return apiRequest<ConversationItem>("/api/v1/conversations", {
    method: "POST",
    body: title ? { title } : {},
    token,
  });
}

export function fetchConversationDetail(
  token: string,
  conversationId: string,
): Promise<ConversationDetailResponse> {
  return apiRequest<ConversationDetailResponse>(`/api/v1/conversations/${conversationId}`, {
    method: "GET",
    token,
  });
}

export function askInConversationRequest(
  token: string,
  conversationId: string,
  question: string,
): Promise<AskQuestionResponse> {
  return apiRequest<AskQuestionResponse>(`/api/v1/conversations/${conversationId}/messages`, {
    method: "POST",
    body: { question },
    token,
  });
}

export function submitFeedbackRequest(
  token: string,
  messageId: string,
  rating: FeedbackRating,
  comment?: string,
): Promise<FeedbackResponse> {
  return apiRequest<FeedbackResponse>(`/api/v1/messages/${messageId}/feedback`, {
    method: "POST",
    body: comment ? { rating, comment } : { rating },
    token,
  });
}
