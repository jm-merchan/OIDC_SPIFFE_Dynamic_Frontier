<script setup lang="ts">
// Inspector de solo lectura de un paso. Los valores que se muestran proceden de su proyección en el servidor.
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { api, ApiError } from "../../lib/api";
import { locale, pageLang, t } from "../../lib/i18n";
import { labIdentity, type Call } from "./types";
import ChoiceMenu from "../ChoiceMenu.vue";
import type { Audit } from "./tokenAudit";

type Fields = Record<string, unknown>;
interface Exchange { headers?: Fields; body?: unknown; error?: string }
interface Token { steps?: number[]; location: string; sha256: string; header: Fields; claims: Fields }
interface Alias { name?: string; issuer?: string; external_id?: string; canonical_id?: string }
interface Entity { name: string; id: string; policies?: string[]; aliases?: Alias[] }
interface Profile { checked_at: string; path: string; namespace: string; settings: Fields; entities?: Entity[]; registration?: Fields }
interface Evidence {
  sql?: {statement: string; executed: boolean; accepted: boolean; error_code?: number | null; credential_ref?: string; lease_ref?: string};
  messages?: {role: string; text: string}[];
  http: {request: (Exchange & {method: string; url: string}) | null; response: (Exchange & {status: number | null}) | null; error?: string};
  tokens: Token[]; profile?: Profile | null; profile_error?: boolean; audit_available: boolean;
}
const roles: Record<string, string> = {
  system: "Mensaje de sistema", developer: "Developer", user: "Usuario", assistant: "Asistente",
  tool: "Herramienta", tools: "Definición de herramienta", tool_choice: "Selección de herramienta",
  response: "Respuesta del modelo", tool_call: "Respuesta del modelo · llamada a herramienta",
};
type Tab = "messages" | "request" | "response" | "jwt" | "profile";

const props = defineProps<{ traceId: string; call: Call; step: number }>();
const emit = defineEmits<{ close: [] }>();
const path = "/api/traces/" + encodeURIComponent(props.traceId) + "/steps/" + encodeURIComponent(props.call.id);
const controller = new AbortController();
const heading = ref<HTMLElement>();
const capture = ref<Evidence | null>(null);
const loading = ref(false);
const error = ref("");
const tab = ref<Tab>("request");
const tokenIndex = ref(0);
const audit = ref<Audit | null>(null);
const checkingAudit = ref(false);
const auditError = ref("");
const auditDetails = ref<HTMLDetailsElement>();
let waitingForAudit = false;
let auditTimer: number | undefined;
const tabs = computed(() => {
  const options: {key: Tab; title: string}[] = [{key: "request", title: t("Petición")}, {key: "response", title: t("Respuesta")}];
  if (capture.value?.messages?.length) options.unshift({key: "messages", title: t("Mensajes del LLM")});
  if (capture.value?.tokens?.length) {
    const jwtOnly = capture.value.tokens.every(hasClaims);
    options.push({key: "jwt", title: (jwtOnly ? "JWT" : t("Tokens")) + " (" + capture.value.tokens.length + ")"});
  }
  if (capture.value?.profile || capture.value?.profile_error) options.push({key: "profile", title: t("Perfil de Vault")});
  return options;
});
const token = computed(() => capture.value?.tokens?.[tokenIndex.value]);
const profile = computed(() => capture.value?.profile);
const exchange = computed(() => tab.value === "request" ? capture.value?.http?.request : capture.value?.http?.response);
const fields = computed(() => props.call.parameter_names);
const date = new Intl.DateTimeFormat(locale(pageLang()), {dateStyle: "medium", timeStyle: "medium"});

function stamp(value: string) {
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? date.format(parsed) : value;
}
function format(value: unknown): string {
  return typeof value === "string" ? value : JSON.stringify(value, null, 2) ?? "";
}
function hasClaims(item: Token) { return Object.keys(item.header).length > 0 || Object.keys(item.claims).length > 0; }
function claim(claims: Fields, key: string): unknown {
  if (Object.hasOwn(claims, key)) return claims[key];
  return key.split(".").reduce<unknown>((value, segment) =>
    value && typeof value === "object" && Object.hasOwn(value, segment) ? (value as Fields)[segment] : undefined, claims);
}
function aliasesFor(subject: unknown) {
  if (typeof subject !== "string" || !subject || subject === "[redacted]" ||
      typeof token.value?.claims.iss !== "string" || !token.value.claims.iss.startsWith("https://")) return [];
  return (profile.value?.entities || []).filter(entity => entity.aliases?.some(alias =>
    alias.issuer === token.value!.claims.iss && alias.external_id === subject && alias.canonical_id === entity.id));
}
const mapping = computed(() => {
  const p = profile.value, jwt = token.value;
  if (!p || !jwt || !hasClaims(jwt) || jwt.location === "response.body.data.token") return [];
  const rows = [
    {key: "iss", setting: "issuer_id", value: jwt.claims.iss, configured: p.settings.issuer_id, entities: [] as Entity[]},
    {key: "header.alg", setting: "supported_algorithms", value: jwt.header.alg, configured: p.settings.supported_algorithms, entities: [] as Entity[]},
    {key: "header.kid", setting: "jwks_uri", value: jwt.header.kid, configured: p.settings.jwks_uri, entities: [] as Entity[]},
    {key: "exp", setting: "clock_skew_leeway", value: jwt.claims.exp, configured: p.settings.clock_skew_leeway, entities: [] as Entity[]},
    {key: String(p.settings.authorization_details_claim || "authorization_details"), setting: "optional_authorization_details",
      value: claim(jwt.claims, String(p.settings.authorization_details_claim || "authorization_details")),
      configured: p.settings.optional_authorization_details, entities: [] as Entity[]},
  ];
  for (const setting of ["user_claim", "actor_claim", "unique_id_claim"]) {
    const key = p.settings[setting];
    if (typeof key !== "string" || !key) continue;
    const value = claim(jwt.claims, key);
    rows.push({key, setting, value, configured: key, entities: setting === "unique_id_claim" ? [] : aliasesFor(value)});
  }
  return rows.filter(row => row.configured != null);
});
const rar = computed(() => {
  if (!token.value || !token.value.location.toLowerCase().includes("x-vault-token") || !capture.value?.http?.request) return [];
  const entries = token.value.claims.authorization_details;
  if (!Array.isArray(entries)) return [];
  let route: string;
  try { route = new URL(capture.value.http.request.url, location.origin).pathname.replace(/^\/v1\//, ""); }
  catch { return []; }
  return entries.filter((entry): entry is Fields => entry && typeof entry === "object" && entry.path === route);
});

async function load() {
  error.value = ""; loading.value = true;
  try {
    capture.value = await api.get(path + "/evidence", controller.signal);
    if (capture.value?.messages?.length) tab.value = "messages";
  }
  catch (e) {
    if (!controller.signal.aborted) error.value = e instanceof ApiError && e.status === 404
      ? t("No hay una captura disponible para este paso.")
      : t("No se pudo cargar la evidencia de este paso.");
  } finally { loading.value = false; }
}
async function loadAudit(retries = 4) {
  if (checkingAudit.value) return;
  window.clearTimeout(auditTimer);
  checkingAudit.value = true; auditError.value = "";
  try {
    audit.value = await api.get(path + "/audit", controller.signal);
    if (audit.value?.status === "pending" && retries > 0 && auditDetails.value?.open && !controller.signal.aborted)
      auditTimer = window.setTimeout(() => loadAudit(retries - 1), 1200);
  }
  catch { if (!controller.signal.aborted) auditError.value = t("No se pudo consultar la auditoría."); }
  finally { checkingAudit.value = false; }
}
function toggleAudit(event: Event) {
  if (!(event.currentTarget as HTMLDetailsElement).open) window.clearTimeout(auditTimer);
  else if (!audit.value || audit.value.status === "pending") loadAudit();
}
function openAudit() {
  const section = auditDetails.value;
  waitingForAudit = !section;
  if (section) {
    section.open = true;
    section.querySelector("summary")?.focus();
  }
}
watch(auditDetails, section => { if (section && waitingForAudit) openAudit(); }, {flush: "post"});
defineExpose({openAudit});
onMounted(() => { heading.value?.focus(); load(); });
onBeforeUnmount(() => { window.clearTimeout(auditTimer); controller.abort(); });
</script>

<template>
  <section class="tf-inspector" :aria-label="t('Evidencia de la llamada')">
    <header class="inspector-head"><div><p class="label">{{ t('Paso {step}', {step}) }} · {{ t(call.title) }}</p>
      <h3 ref="heading" tabindex="-1" class="ui">{{ t('Evidencia de la llamada') }}</h3>
      <p v-if="labIdentity(call)" class="small">{{ labIdentity(call) }}</p></div>
      <button class="btn btn-sm" type="button" @click="emit('close')">{{ t('Cerrar') }}</button>
    </header>
    <p v-if="loading" role="status">{{ t('Cargando evidencia…') }}</p>
    <div v-else-if="error" class="stack"><p class="notice notice-warn" role="alert">{{ error }}</p>
      <div><button type="button" class="btn btn-sm" @click="load">{{ t('Volver a consultar') }}</button></div></div>
    <section v-else-if="capture?.sql" class="sql-evidence stack">
      <h4 class="ui">{{ t('Resultado SQL') }}</h4>
      <dl class="key-values">
        <div><dt>{{ t('Conexión aceptada') }}</dt><dd>{{ t(capture.sql.accepted ? 'Sí' : 'No') }}</dd></div>
        <div><dt>{{ t('Sentencia ejecutada') }}</dt><dd>{{ t(capture.sql.executed ? 'Sí' : 'No') }}</dd></div>
        <div v-if="capture.sql.error_code != null"><dt>{{ t('Código de error MySQL') }}</dt><dd><code>{{ capture.sql.error_code }}</code></dd></div>
        <div v-if="capture.sql.credential_ref"><dt>{{ t('Referencia de la credencial') }}</dt><dd><code>{{ capture.sql.credential_ref }}</code></dd></div>
        <div v-if="capture.sql.lease_ref"><dt>{{ t('Referencia del lease') }}</dt><dd><code>{{ capture.sql.lease_ref }}</code></dd></div>
      </dl>
      <pre v-if="capture.sql.statement" tabindex="0" :aria-label="t('Sentencia SQL')"><code>{{ capture.sql.statement }}</code></pre>
    </section>
    <template v-else-if="capture?.http">
      <div class="tf-inspector-grid">
        <nav class="sections" :aria-label="t('Secciones de evidencia')">
          <button v-for="item in tabs" :key="item.key" type="button" :aria-pressed="tab === item.key" @click="tab=item.key">{{ item.title }}</button>
        </nav>
        <section v-if="tab === 'messages'" class="value stack llm-messages">
          <h4 class="ui">{{ t('Mensajes del LLM') }}</h4>
          <p class="small">{{ t('Los mensajes internos se quedan en esta sesión. El chat envía a LangSmith la pregunta y la respuesta final si la exportación está activa.') }}</p>
          <article v-for="(row, index) in capture.messages" :key="index" :data-role="row.role">
            <h5 class="label">{{ t(roles[row.role] || row.role) }}</h5>
            <pre tabindex="0">{{ row.text }}</pre>
          </article>
        </section>
        <section v-else-if="tab === 'request' || tab === 'response'" class="value stack">
          <h4 class="ui">{{ t(tab === 'request' ? 'Petición HTTP' : 'Respuesta HTTP') }}</h4>
          <p v-if="tab === 'request' && capture.http.request"><code class="break">{{ capture.http.request.method }} {{ capture.http.request.url }}</code></p>
          <p v-if="tab === 'response' && capture.http.response?.status != null"><strong class="http-code" :data-http="capture.http.response.status">HTTP {{ capture.http.response.status }}</strong></p>
          <p v-if="!exchange" class="small">{{ t('Sin intercambio registrado en esta sección.') }}</p>
          <template v-else>
            <details open><summary>{{ t('Cabeceras') }}</summary>
              <dl v-if="exchange.headers && Object.keys(exchange.headers).length" class="key-values"><div v-for="(value,key) in exchange.headers" :key="key">
                <dt><code>{{ key }}</code></dt><dd><code class="break">{{ format(value) }}</code></dd></div></dl>
              <p v-else class="small">{{ t('Sin cabeceras registradas.') }}</p>
            </details>
            <details open><summary>{{ t('Cuerpo') }}</summary>
              <pre v-if="exchange.body != null && exchange.body !== ''" tabindex="0"><code>{{ format(exchange.body) }}</code></pre>
              <p v-else class="small">{{ t('Sin cuerpo registrado.') }}</p>
            </details>
          </template>
          <p v-if="exchange?.error || (tab === 'response' && capture.http.error)" class="notice notice-warn">{{ exchange?.error || capture.http.error }}</p>
        </section>

        <section v-else-if="tab === 'jwt' && token" class="value stack">
          <h4 class="ui">{{ t(hasClaims(token) ? 'JWT descodificado' : 'Huella del token') }}</h4>
          <ChoiceMenu v-if="capture.tokens.length > 1" v-model="tokenIndex" :label="t('Token capturado')"
                      :options="capture.tokens.map((item, i) => ({id: i, label: item.location}))"/>
          <code v-else class="break">{{ token.location }}</code>
          <div class="fingerprint"><strong>SHA-256</strong><code class="break">{{ token.sha256 }}</code></div>
          <p v-if="token.steps?.length" class="small">{{ t('Misma huella en la traza') }} ·
            {{ token.steps.map(step => t('Paso {step}', {step})).join(' · ') }}
          </p>
          <template v-if="hasClaims(token)">
            <details open><summary>{{ t('Cabecera del JWT') }}</summary><pre tabindex="0"><code>{{ format(token.header) }}</code></pre></details>
            <details open><summary>{{ t('Claims del JWT') }}</summary><pre tabindex="0"><code>{{ format(token.claims) }}</code></pre></details>
          </template>
          <template v-if="mapping.length">
            <h4 class="ui">{{ t('Campos del JWT y configuración de Vault') }}</h4>
            <p class="small">{{ t('Las columnas comparan la captura de esta llamada con el perfil consultado el {date}.', {date: stamp(profile!.checked_at)}) }}</p>
            <div class="table-wrap" role="region" :aria-label="t('Campos del JWT y configuración de Vault')" tabindex="0">
              <table class="table mapping"><thead><tr><th scope="col">{{ t('Campo') }}</th><th scope="col">{{ t('Valor en el token') }}</th><th scope="col">{{ t('Configuración de Vault') }}</th></tr></thead>
                <tbody><tr v-for="row in mapping" :key="row.setting">
                  <th scope="row"><code>{{ row.key }}</code></th>
                  <td><code v-if="row.value != null">{{ format(row.value) }}</code><span v-else>{{ t('Ausente') }}</span></td>
                  <td><code>{{ row.setting }} = {{ format(row.configured) }}</code>
                    <p v-for="entity in row.entities" :key="entity.id" class="small">{{ t('Alias coincidente') }} · {{ entity.name }} · <code>{{ entity.id }}</code></p></td>
                </tr></tbody>
              </table>
            </div>
            <p v-if="call.source === 'serie-ciba'" class="small">{{ t('Verify firma el sub del Validador y el actor-token.sub del cliente CIBA. Vault resuelve ambos alias y aplica el RAR firmado.') }}</p>
            <p v-else-if="call.layer_mode === 'obo'" class="small">{{ t('En OBO, user_claim identifica a la persona y actor_claim al agente delegado. El alias correlaciona el emisor y el identificador externo con la entidad de Vault.') }}</p>
          </template>
          <div v-for="(entry,i) in rar" :key="i" class="stack">
            <template v-if="entry.required_parameters || entry.allowed_parameters || entry.denied_parameters">
              <h4 class="ui">{{ t('Parámetros del RAR para esta ruta') }}</h4>
              <code class="break">{{ entry.path }}</code>
              <dl class="key-values"><div v-for="key in ['required_parameters','allowed_parameters','denied_parameters'].filter(k => entry[k] != null)" :key="key">
                <dt><code>{{ key }}</code></dt><dd><code>{{ format(entry[key]) }}</code></dd></div></dl>
              <p v-if="fields" class="small">{{ t('Campos presentes en la petición') }} · <code>{{ fields.join(', ') || t('Ninguno') }}</code></p>
            </template>
          </div>
        </section>

        <section v-else-if="tab === 'profile'" class="value stack">
          <h4 class="ui">{{ t('Perfil de Vault') }}</h4>
          <p v-if="!profile" class="notice notice-warn">{{ t('No se pudo consultar el perfil actual de Vault.') }}</p>
          <template v-else>
            <p><code class="break">{{ profile.namespace }} · {{ profile.path }}</code></p>
            <p class="small">{{ t('Configuración consultada el {date}.', {date: stamp(profile.checked_at)}) }}</p>
            <details open><summary>{{ t('Configuración del perfil OAuth') }}</summary><pre tabindex="0"><code>{{ format(profile.settings) }}</code></pre></details>
            <details v-for="entity in profile.entities" :key="entity.id"><summary>{{ t('Entidad') }} · {{ entity.name }}</summary>
              <pre tabindex="0"><code>{{ format(entity) }}</code></pre></details>
            <details v-if="profile.registration && Object.keys(profile.registration).length"><summary>Agent Registry</summary>
              <pre tabindex="0"><code>{{ format(profile.registration) }}</code></pre></details>
          </template>
        </section>
      </div>

      <details v-if="call.target === 'vault' && capture.audit_available" ref="auditDetails" class="audit" @toggle="toggleAudit">
        <summary>{{ t('Auditoría de Vault') }}</summary>
        <p v-if="checkingAudit" role="status">{{ t('Buscando los eventos de esta llamada…') }}</p>
        <p v-if="auditError" class="notice notice-warn" role="alert">{{ auditError }}</p>
        <template v-if="audit">
          <p class="small">{{ t(audit.status === 'found' ? 'Petición y respuesta correlacionadas por request_id y traceparent.' : audit.status === 'pending' ? 'La pareja de eventos aún está incompleta.' : 'La fuente de auditoría no está disponible.') }}</p>
          <article v-for="(event,i) in audit.events" :key="i" class="audit-entry stack">
            <h4 class="ui">{{ t(event.type === 'request' ? 'Petición' : event.type === 'response' ? 'Respuesta' : event.type) }} · {{ stamp(event.time) }}</h4>
            <dl class="key-values">
              <div v-for="key in (['request_id','traceparent','namespace','path','operation','entity_id'] as const).filter(k => event[k])" :key="key">
                <dt><code>{{ key }}</code></dt><dd><code>{{ event[key] }}</code></dd></div>
              <div v-if="event.actor"><dt>actor</dt><dd><code>{{ format(event.actor) }}</code></dd></div>
              <div v-if="event.policies?.length"><dt>policies</dt><dd><code>{{ event.policies.join(', ') }}</code></dd></div>
              <div v-if="event.policy_results?.allowed != null"><dt>policy_results.allowed</dt><dd><code>{{ event.policy_results.allowed }}</code></dd></div>
              <div v-if="event.policy_results?.granting_policies?.length"><dt>granting_policies</dt><dd><code>{{ event.policy_results.granting_policies.join(', ') }}</code></dd></div>
            </dl>
            <p v-if="event.error" class="notice notice-warn">{{ event.error }}</p>
            <details><summary>{{ t('Ver registro de auditoría') }}</summary><pre tabindex="0"><code>{{ format(event) }}</code></pre></details>
          </article>
        </template>
        <button v-if="!checkingAudit && (auditError || audit?.status !== 'found')" type="button" class="btn btn-sm" @click="loadAudit()">{{ t('Volver a consultar') }}</button>
      </details>
    </template>
  </section>
</template>

<style scoped>
.tf-inspector { margin-top:var(--space-6); padding:var(--space-6); background:var(--c-bg); border-radius:var(--radius-md); min-width:0; }
.inspector-head { display:flex; align-items:start; justify-content:space-between; gap:var(--space-3); margin-bottom:var(--space-4); }
.inspector-head h3, .value h4, .audit-entry h4 { margin:0; }
.tf-inspector-grid { display:grid; grid-template-columns:minmax(9rem,12rem) minmax(0,1fr); gap:var(--space-4); align-items:start; }
.llm-messages article { min-width:0; border-top:1px solid var(--c-border); padding-top:var(--space-3); }
.llm-messages pre { white-space:pre-wrap; overflow-wrap:anywhere; max-height:22rem; overflow:auto; margin:var(--space-2) 0 0; font:inherit; }
.llm-messages [data-role="tool_call"] pre, .llm-messages [data-role="tools"] pre { font-family:monospace; }
.sections { display:grid; gap:var(--space-2); }
.sections button { text-align:left; border:1px solid transparent; border-radius:var(--radius-sm); background:var(--c-surface); color:var(--c-text); padding:var(--space-2) var(--space-3); cursor:pointer; }
.sections button[aria-pressed="true"] { border-color:var(--color-accent-strong); }
.value, .audit-entry { background:var(--c-surface); border-radius:var(--radius-sm); min-width:0; padding:var(--space-4); }
.value details > summary, .audit details > summary { cursor:pointer; }
.value details > pre, .value details > p, .audit details > pre { margin-top:var(--space-2); }
.key-values { margin:var(--space-2) 0; display:grid; gap:var(--space-2); }
.key-values > div { display:grid; grid-template-columns:minmax(0,1fr) minmax(0,2fr); gap:var(--space-2); border-bottom:1px solid var(--c-border); padding-bottom:var(--space-1); }
.key-values dt,.key-values dd,.mapping td,.mapping th { min-width:0; margin:0; overflow-wrap:anywhere; }
.fingerprint { display:grid; gap:var(--space-1); }
.mapping { min-width:30rem; }
.mapping td code { white-space:pre-wrap; }
.audit { margin-top:var(--space-4); padding-top:var(--space-3); border-top:1px solid var(--c-border); }
.audit > :not(summary) { margin-top:var(--space-3); }
@media(max-width:700px){.tf-inspector {padding:var(--space-3)}.tf-inspector-grid {grid-template-columns:minmax(0,1fr)}.sections {grid-template-columns:repeat(2,minmax(0,1fr))}}
</style>
