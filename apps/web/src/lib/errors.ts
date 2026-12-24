import { ApiError } from "./api";

export interface DescribedError {
  message: string;
  requestId: string | null;
}

/** Turn any thrown value into copy suitable for an inline alert. */
export function describeApiError(error: unknown): DescribedError {
  if (error instanceof ApiError) {
    return { message: error.message, requestId: error.requestId ?? null };
  }
  if (error instanceof Error) {
    return { message: error.message, requestId: null };
  }
  return { message: "Unexpected error. Please try again.", requestId: null };
}

export function formatApiError(error: unknown): string {
  const { message, requestId } = describeApiError(error);
  return requestId === null ? message : `${message} (request ${requestId})`;
}
