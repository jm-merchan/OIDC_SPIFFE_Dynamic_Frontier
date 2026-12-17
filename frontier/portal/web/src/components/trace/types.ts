import { locale, pageLang, t } from "../../lib/i18n";

export interface TraceSummary {
  traceId: string; operation: string; started_ms: number; duration_ms: number | null;
  langsmith?: { status: string; url?: string; code?: number };
  busy: boolean; failed: boolean; count: number;
}
export interface Call {
  id: string; source: string; target: string; title: string; detail: string;
  layers?: Record<"human" | "ceiling" | "agent" | "rar", "applied" | "unused" | "unknown"> | null;
  phase?: string; agent_name?: string; step_kind?: string; model?: string; token_hash?: string;
  scope?: string; provider_request_id?: string; request_id?: string; entity_id?: string;
  api_key_id?: string; lease_hash?: string; service_account?: string; subject?: string;
  federation_rule?: string; client_id_hash?: string; jti_hash?: string;
  issued_trace?: string; ttl?: number; input_tokens?: number; output_tokens?: number; issuer_path?: string;
  workload?: string;
  layer_mode?: "obo" | "agent" | "native";
  namespace?: string; vault_path?: string;
  expected_http?: number; protocol?: "mysql" | "http"; result_label?: string;
  has_evidence?: boolean;
  parameter_names?: string[];
  active: boolean; state: "running" | "ok" | "error"; http_status: number | null;
  response_recorded: boolean; offset_ms: number; duration_ms: number | null;
}
export interface Trace extends TraceSummary {
  actors: { id: string; name: string }[];
  calls: Call[];
}

const labOperations = ["Identidad sin delegación", "Parámetros RAR", "Revocación selectiva", "Deshabilitar una identidad", "Eliminar una identidad"];
const operatorPaths = new Set(["auth/serie-lab-operador/login", "auth/token/revoke-oauth", "identity/entity/name/serie-lab-agente",
  "identity/entity-alias", "agent-registry/registration/display-name/serie-lab-agente", "agent-registry/register", "sys/policies/acl/serie-lab-agente"]);

// Older sessions recorded the process (Lumen) as the caller. Only resolve known operations of the isolated lab.
export function withLabActors<T extends Pick<Trace, "operation" | "calls" | "actors">>(trace: T): T {
  if (!trace.calls?.length || !trace.actors.some(actor => actor.id === "lumen")) return trace;
  const isLab = trace.calls.some(call => call.namespace === "serie-lab")
    || labOperations.some(op => trace.operation === op || trace.operation === t(op));
  if (!isLab) return trace;
  const calls = trace.calls.map(call => {
    if (call.source !== "lumen") return call;
    if (call.target === "verify" && call.detail === "POST /oauth2/token") return { ...call, source: "agent" };
    if (call.target !== "vault" || call.namespace !== "serie-lab") return call;
    if (call.layer_mode === "agent") return { ...call, source: "agent" };
    if (operatorPaths.has(call.vault_path ?? "")) return { ...call, source: "operator" };
    return call;
  });
  const names = new Map(trace.actors.map(actor => [actor.id, actor.name]));
  names.set("agent", t("Agente de prueba"));
  names.set("operator", t("Operador del portal"));
  const ids = new Set([...calls.map(call => call.source), ...calls.map(call => call.target)]);
  return { ...trace, calls, actors: Array.from(ids, id => ({ id, name: names.get(id) ?? id })) };
}

// The backend records the caller for each lab request. The reader can use either grant.
export function labIdentity(call?: Call): string {
  if (call?.workload) return call.workload + " · " + t("Agente autónomo");
  if (call?.source === "serie-ciba") return t(call.target === "vault" ? "serie-ciba · JWT del Validador" : "serie-ciba · cliente confidencial");
  if (call?.source === "reader") {
    if (call.layer_mode === "obo") return t("serie-lab-lector · en nombre de la persona (OBO)");
    if (call.layer_mode === "agent") return t("serie-lab-lector · token propio, sin persona");
    return "serie-lab-lector";
  }
  if (call?.source === "operator") return t("Operador del laboratorio · AppRole");
  if (call?.source === "agent") return t("serie-lab-agente · agente autónomo");
  return "";
}

export function destinations(trace: Trace) {
  const ids = new Set(trace.calls.map(call => call.target));
  return trace.actors.filter(actor => ids.has(actor.id));
}

const number = new Intl.NumberFormat(locale(pageLang()), { maximumFractionDigits: 2 });

export function duration(ms: number | null) {
  if (ms === null) return t("En curso");
  return ms >= 1000 ? number.format(ms / 1000) + " s" : number.format(ms) + " ms";
}

export function callStatus(call: Call) {
  if (call.active) return t("En curso");
  if (call.protocol === "mysql" && call.result_label) return t(call.result_label);
  if (call.http_status === 403) return t("Denegada · HTTP 403");
  if (call.http_status) return "HTTP " + call.http_status;
  return t(call.state === "error" ? "Con error" : "Completada");
}
