export interface ApiErrorEnvelope {
  error?: {
    code?: string;
    message?: string;
    details?: unknown;
  };
}

export type UserRole = "user" | "admin";

export interface UserResponse {
  id: string;
  email: string;
  full_name: string;
  role: UserRole;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface LoginInput {
  email: string;
  password: string;
}

export interface RegisterInput {
  email: string;
  full_name: string;
  password: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
}

export interface PaginatedResponse<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export type DocumentStatus = "processing" | "ready" | "failed";
export type DocumentVisibility = "private" | "shared";

export interface DocumentItem {
  id: string;
  owner_id: string;
  title: string;
  original_filename: string;
  file_type: string;
  file_size: number;
  file_hash: string;
  status: DocumentStatus;
  error_message: string | null;
  visibility: DocumentVisibility;
  page_count: number | null;
  created_at: string;
  updated_at: string;
}

export interface CitationItem {
  index: number;
  chunk_id: string;
  document_id: string;
  document_title: string;
  page_number: number | null;
  snippet: string;
  score: number;
}

export type FeedbackRating = "up" | "down";
export type MessageRole = "user" | "assistant";

export interface MessageItem {
  id: string;
  conversation_id: string;
  role: MessageRole;
  content: string;
  citations: CitationItem[];
  closest_sources: CitationItem[];
  abstained: boolean;
  latency_ms: number | null;
  user_feedback: FeedbackRating | null;
  created_at: string;
}

export interface ConversationItem {
  id: string;
  user_id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ConversationDetailResponse extends ConversationItem {
  messages: MessageItem[];
}

export interface AskQuestionResponse {
  conversation: ConversationItem;
  user_message: MessageItem;
  assistant_message: MessageItem;
}

export interface FeedbackResponse {
  id: string;
  message_id: string;
  user_id: string;
  rating: FeedbackRating;
  comment: string | null;
  created_at: string;
  updated_at: string;
}
