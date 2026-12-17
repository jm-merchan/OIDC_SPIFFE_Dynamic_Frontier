// Same-origin JSON calls to the Python API (chatbot/app/api_*.py). The session is the HttpOnly cookie; nothing
// sensitive is kept in browser storage. Mutating calls carry X-Lumen-Request, which a cross-site form cannot set.
import { pageLang } from "./i18n";

export class ApiError extends Error {
  status: number;
  data: any;
  constructor(status: number, message: string, data: any) {
    super(message);
    this.status = status;
    this.data = data;
  }
}

async function call(method: string, path: string, body?: unknown, signal?: AbortSignal) {
  const headers: Record<string, string> = { "X-Lumen-Language": pageLang(), Accept: "application/json" };
  if (method !== "GET") headers["X-Lumen-Request"] = "1";
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(path, {
    method, headers, signal, credentials: "same-origin", cache: "no-store",
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  let data: any = null;
  try { data = await response.json(); } catch { /* empty or non-JSON body */ }
  // The header follows the session as any call reports it (the live call flow polls), so an expired session swaps
  // "change user" for the sign-in button without a reload.
  const signedIn = response.status === 401 ? false : typeof data?.authenticated === "boolean" ? data.authenticated : null;
  if (signedIn !== null && typeof window !== "undefined") window.dispatchEvent(new CustomEvent("lumen:auth", { detail: signedIn }));
  if (!response.ok) throw new ApiError(response.status, data?.message || "", data);
  return data;
}

export const api = {
  get: (path: string, signal?: AbortSignal) => call("GET", path, undefined, signal),
  post: (path: string, body: unknown = {}, signal?: AbortSignal) => call("POST", path, body, signal),
};

/** Session summary shared by every page (GET /api/session). */
export interface SessionInfo {
  authenticated: boolean;
  name: string;
  role: string | null;
  role_label: string;
  can_reveal: boolean;
  task_agent: string;
  task_agent_label: string;
  busy: boolean;
  lab_http: boolean;
  last_trace: string;
}
