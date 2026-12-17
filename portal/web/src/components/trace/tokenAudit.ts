import type { api } from "../../lib/api";
import type { Call, Trace } from "./types";

export interface AuditEvent {
  time: string; type: string; request_id: string; namespace?: string; path?: string; operation?: string;
  traceparent?: string; entity_id?: string; actor?: unknown; policies?: string[];
  policy_results?: {allowed?: boolean | null; granting_policies?: string[]}; data_hmac?: Record<string, unknown>; error?: string;
}
export interface Audit { status: "found" | "pending" | "unavailable"; events: AuditEvent[] }
interface Capture {
  http: { request: { body?: Record<string, unknown>; headers: Record<string, string> }; response?: {status: number} };
  tokens: { location: string; sha256: string; claims: Record<string, unknown> }[];
}
export type Finding =
  | { kind: "revoked"; step: number; stepId: string; issuer: string; jti: string; revokeId: string; deniedId: string }
  | { kind: "invalid" | "unavailable" | "unspecified" }
  | { kind: "reason"; error: string };

export function priorRevocations(trace: Trace, call: Call) {
  return trace.calls.slice(0, trace.calls.indexOf(call)).filter(step => step.target === "vault"
    && step.namespace === call.namespace && step.vault_path === "auth/token/revoke-oauth");
}

// The session API only returns 'found' for a native request/response pair with the
// same request_id, traceparent, namespace and path. Incomplete pairs cannot prove a cause.
async function auditPair(path: string, signal: AbortSignal, read: typeof api.get) {
  let audit: Audit = await read(path + "/audit", signal);
  for (let retry = 0; audit.status === "pending" && retry < 2; retry++) {
    await new Promise(resolve => setTimeout(resolve, 600));
    signal.throwIfAborted();
    audit = await read(path + "/audit", signal);
  }
  if (audit.status !== "found") return null;
  const request = audit.events.find(e => e.type === "request");
  const response = audit.events.find(e => e.type === "response");
  return request && response && request.request_id === response.request_id ? {request, response} : null;
}

export async function inspectDenial(trace: Trace, call: Call, signal: AbortSignal, read: typeof api.get): Promise<Finding> {
  const base = "/api/traces/" + encodeURIComponent(trace.traceId) + "/steps/";
  const path = base + encodeURIComponent(call.id);
  const denied = await auditPair(path, signal, read);
  if (!denied) return {kind: "unavailable"};
  const errors = [denied.request.error, denied.response.error].filter((s): s is string => !!s);
  // Keep a specific policy/identity error even if the same trace also contains a revocation.
  const specific = errors.find(e => !["permission denied", "invalid token", "revoked", "invalid request", "vault_error"].includes(e));
  if (specific) return {kind: "reason", error: specific};
  const fallback: Finding = {kind: errors.includes("invalid token") ? "invalid" : "unspecified"};
  const candidates = priorRevocations(trace, call).filter(step => step.has_evidence && step.http_status != null
    && step.http_status >= 200 && step.http_status < 300);
  if (!candidates.length || !errors.some(e => ["permission denied", "invalid token", "revoked"].includes(e))) return fallback;

  const capture: Capture = await read(path + "/evidence", signal);
  const token = capture.tokens.find(t => t.location === "request.headers.X-Vault-Token"
    && capture.http.request.headers["X-Vault-Token"] === "sha256:" + t.sha256);
  const { iss, jti, exp } = token?.claims ?? {};
  const deniedAt = Date.parse(denied.request.time);
  if (typeof iss !== "string" || !iss.startsWith("https://") || typeof jti !== "string" || !jti || jti.startsWith("[")
      || typeof exp !== "number" || !(deniedAt < exp * 1000)) return fallback;

  let missingAudit = false;
  for (const step of candidates.reverse()) {
    const revokePath = base + encodeURIComponent(step.id);
    const revoke: Capture = await read(revokePath + "/evidence", signal);
    const body = revoke.http.request.body;
    if (body?.issuer !== iss || body.unique_id !== jti || revoke.http.response?.status !== step.http_status) continue;
    const pair = await auditPair(revokePath, signal, read);
    if (!pair) { missingAudit = true; continue; }
    const revokedAt = Date.parse(pair.response.time);
    if (pair.request.operation === "update" && pair.response.policy_results?.allowed === true
        && !pair.request.error && !pair.response.error && revokedAt <= deniedAt
        && typeof body.exp === "number" && deniedAt < revokedAt + body.exp * 1000) {
      return {kind: "revoked", step: trace.calls.indexOf(step) + 1, stepId: step.id, issuer: iss, jti,
        revokeId: pair.response.request_id, deniedId: denied.request.request_id};
    }
  }
  return missingAudit && fallback.kind !== "invalid" ? {kind: "unavailable"} : fallback;
}
