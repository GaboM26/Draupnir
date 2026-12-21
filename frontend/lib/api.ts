// The JSON API, reached through this app's /api proxy (next.config.ts).

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly fundTicker?: string, // the ticker is a fund: show the fund page instead
  ) {
    super(message);
    this.name = "ApiError";
  }
}

/** The API's URL for `path` with the given query (blank values left out). */
export function apiUrl(path: string, query: Record<string, string | undefined> = {}): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value) params.set(key, value);
  }
  const search = params.toString();
  return `/api/${path}${search ? `?${search}` : ""}`;
}

/** GET an API page; an error answer ({error}, any status) throws ApiError with its message. */
export async function getJson<T>(path: string, query: Record<string, string | undefined> = {}): Promise<T> {
  return answer<T>(await fetch(apiUrl(path, query)));
}

/** POST a form (e.g. a file upload) to the API; errors as getJson. */
export async function postForm<T>(path: string, form: FormData): Promise<T> {
  return answer<T>(await fetch(apiUrl(path), { method: "POST", body: form }));
}

async function answer<T>(response: Response): Promise<T> {
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    // not JSON: the proxy could not reach the API, or it crashed before answering
  }
  if (!response.ok) {
    const answer = (body ?? {}) as { error?: unknown; errors?: unknown; fund_ticker?: unknown };
    const errors = Array.isArray(answer.errors) ? answer.errors.join(" ") : ""; // the financial summary's
    const message = typeof answer.error === "string" ? answer.error : errors || `The server answered ${response.status}.`;
    const fundTicker = typeof answer.fund_ticker === "string" ? answer.fund_ticker : undefined;
    throw new ApiError(message, response.status, fundTicker);
  }
  if (body === null) {
    throw new ApiError("The server's answer could not be read.", response.status);
  }
  return body as T;
}
