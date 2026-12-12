import type { ApiErrorEnvelope } from "./types";

const rawBaseUrl = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "";
const API_BASE_URL = rawBaseUrl.replace(/\/$/, "");

type RefreshHandler = () => Promise<string | null>;

let activeRefreshHandler: RefreshHandler | null = null;
let inFlightRefreshPromise: Promise<string | null> | null = null;

export function registerRefreshHandler(handler: RefreshHandler | null): void {
  activeRefreshHandler = handler;
  if (!handler) {
    inFlightRefreshPromise = null;
  }
}

async function refreshAccessTokenOnce(): Promise<string | null> {
  if (!activeRefreshHandler) {
    return null;
  }
  if (!inFlightRefreshPromise) {
    inFlightRefreshPromise = activeRefreshHandler().finally(() => {
      inFlightRefreshPromise = null;
    });
  }
  return inFlightRefreshPromise;
}

export class ApiError extends Error {
  status: number;
  code: string;
  details: unknown;

  constructor(status: number, code: string, message: string, details: unknown = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  body?: unknown;
  formData?: FormData;
  token?: string | null;
  onUnauthorized?: () => void;
  retryOnUnauthorized?: boolean;
}

function shouldAttemptSilentRefresh(
  path: string,
  token: string | null | undefined,
  retryOnUnauthorized: boolean,
): boolean {
  if (!token || !retryOnUnauthorized || !activeRefreshHandler) {
    return false;
  }
  return (
    !path.startsWith("/api/v1/auth/login") &&
    !path.startsWith("/api/v1/auth/register") &&
    !path.startsWith("/api/v1/auth/refresh") &&
    !path.startsWith("/api/v1/auth/logout")
  );
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const {
    method = "GET",
    body,
    formData,
    token,
    onUnauthorized,
    retryOnUnauthorized = true,
  } = options;
  const headers: Record<string, string> = {};

  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  let requestBody: BodyInit | undefined;
  if (formData !== undefined) {
    requestBody = formData;
  } else if (body !== undefined) {
    requestBody = JSON.stringify(body);
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      method,
      headers,
      credentials: "include",
      body: requestBody,
    });
  } catch {
    throw new ApiError(
      0,
      "NETWORK_ERROR",
      "Unable to reach the server. Check that the backend is running.",
    );
  }

  if (response.status === 204) {
    return undefined as T;
  }

  if (response.status === 401 && shouldAttemptSilentRefresh(path, token, retryOnUnauthorized)) {
    const refreshedToken = await refreshAccessTokenOnce();
    if (refreshedToken) {
      return apiRequest<T>(path, {
        ...options,
        token: refreshedToken,
        retryOnUnauthorized: false,
      });
    }
  }

  let parsed: unknown = null;
  try {
    parsed = await response.json();
  } catch {
    // Non-JSON responses fall back to generic status messages below.
  }

  if (!response.ok) {
    const envelope = (parsed ?? {}) as ApiErrorEnvelope;
    const code = envelope.error?.code ?? `HTTP_${response.status}`;
    const message = envelope.error?.message ?? "Request failed.";
    const details = envelope.error?.details ?? null;

    if (response.status === 401 && token && onUnauthorized) {
      onUnauthorized();
    }

    throw new ApiError(response.status, code, message, details);
  }

  return parsed as T;
}
