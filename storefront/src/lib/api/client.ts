import createClient from "openapi-fetch";

import type { components, paths as CommercePaths } from "./commerce-api";
import type { paths as SearchPaths } from "./search-api";

type ErrorResponse = components["schemas"]["ErrorResponse"];

const TIMEOUT_MS = 10_000;

/**
 * A failed request. `code` is the stable name from the API's error schema, or one of ours:
 * "timeout", "network_error", or "unknown_error" when the body does not follow the schema.
 */
export class ApiError extends Error {
  override readonly name = "ApiError";

  constructor(
    /** HTTP status; null when no answer came. */
    readonly status: number | null,
    readonly code: string,
    message: string,
    options?: ErrorOptions,
    /** The whole error of the API; some have more fields, such as short_items. */
    readonly detail?: ErrorResponse["error"],
  ) {
    super(message, options);
  }
}

function isErrorResponse(body: unknown): body is ErrorResponse {
  const error = (body as Partial<ErrorResponse> | null | undefined)?.error;
  return typeof error?.code === "string" && typeof error.message === "string";
}

function fetchWithTimeout(request: Request): Promise<Response> {
  const signal = AbortSignal.any([request.signal, AbortSignal.timeout(TIMEOUT_MS)]);
  return fetch(request, { signal });
}

// Next.js puts the NEXT_PUBLIC_ values into the browser code; next.config.ts sets them.
// The server reads the plain variables, so its address can differ from the public one.
export const commerceApi = createClient<CommercePaths>({
  baseUrl:
    process.env.COMMERCE_API_URL ||
    process.env.NEXT_PUBLIC_COMMERCE_API_URL ||
    "http://127.0.0.1:8101",
  fetch: fetchWithTimeout,
});

/**
 * commerce-api for endpoints that need the session cookie; only for the browser. The address is part
 * of the store itself, and next.config.ts passes the requests on.
 */
export const sessionApi = createClient<CommercePaths>({
  baseUrl: "/api/commerce",
  fetch: fetchWithTimeout,
});

export const searchApi = createClient<SearchPaths>({
  baseUrl:
    process.env.SEARCH_API_URL ||
    process.env.NEXT_PUBLIC_SEARCH_API_URL ||
    "http://127.0.0.1:8102",
  fetch: fetchWithTimeout,
});

/**
 * Return the data of a request, or throw an ApiError:
 * `const page = await unwrap(commerceApi.GET("/products", { params: { query: { limit: 8 } } }))`.
 * A request that the caller cancels rejects with its AbortError.
 */
export async function unwrap<T>(
  request: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  try {
    const { data, error, response } = await request;
    if (response.ok) return data as T;
    if (isErrorResponse(error)) {
      const { code, message } = error.error;
      throw new ApiError(response.status, code, message, undefined, error.error);
    }
    const message = `The API answered with status ${response.status}`;
    throw new ApiError(response.status, "unknown_error", message);
  } catch (cause) {
    if (cause instanceof DOMException && cause.name === "TimeoutError") {
      throw new ApiError(null, "timeout", "The API did not answer in time", { cause });
    }
    // This is how fetch reports that it could not connect.
    if (cause instanceof TypeError) {
      throw new ApiError(null, "network_error", "The API cannot be reached", { cause });
    }
    throw cause;
  }
}
