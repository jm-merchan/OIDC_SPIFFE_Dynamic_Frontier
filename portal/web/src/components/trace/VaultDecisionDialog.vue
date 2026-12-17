<script setup lang="ts">
// Cada apertura consulta las ACL actuales. El resultado histórico se toma del paso de la traza.
import { t, locale, pageLang } from "../../lib/i18n";
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { api, ApiError } from "../../lib/api";
import PermissionLayers from "./PermissionLayers.vue";
import { inspectDenial, priorRevocations, type Finding } from "./tokenAudit";
import type { Trace } from "./types";

type Key = "human" | "ceiling" | "agent" | "rar";
interface Rule { path: string; capabilities: string[]; template?: string }
interface Policy { name: string; url: string; source: string; available: boolean; hcl: string; rules: Rule[] }
interface Layer {
  key: Key; identity: string; kind: string; message: string; readable: boolean; policies: Policy[];
  request: { capabilities: string[]; denied: boolean; allows: boolean; sources: { policy: string; path: string }[] };
}
interface Row {
  path: string; requested: boolean; result: string[]; standing: string[]; missing: Key[];
  cells: Record<string, { capabilities: string[]; denied: boolean; policies: string[] }>;
}
interface Decision {
  mode: "agent" | "obo"; title: string; number: number; layers: Layer[]; others: Layer[]; rows: Row[];
  request: { path: string; method: string; required: string[] };
  computed: boolean | null; observed: boolean | null; http_status: number | null; blocking: Key[]; agrees: boolean | null;
  condition?: string; parameters?: {required_parameters?: string[]; allowed_parameters?: Record<string, unknown>; denied_parameters?: Record<string, unknown>};
  parameter_names?: string[]; checked_at: string; rar_status: "recorded" | "missing" | "unsupported" | "unavailable"; request_id?: string;
}

const props = defineProps<{ trace: Trace; stepId: string; hasEvidence: boolean }>();
const emit = defineEmits<{ close: [openAudit: boolean] }>();
const dialog = ref<HTMLDialogElement>();
const data = ref<Decision | null>(null);
const error = ref("");
const controller = new AbortController();
const call = computed(() => props.trace.calls.find(item => item.id === props.stepId));
const rejected = computed(() => call.value?.http_status === 401 || call.value?.http_status === 403);
const finding = ref<Finding | null>(null);
const checking = ref(false);
const tokenRejected = computed(() => finding.value?.kind === "revoked" || finding.value?.kind === "invalid");
// Older traces can contain the exercise's expected revocation as a condition.
// Only report that cause when the audit and the captured token identify it.
const exerciseCondition = computed(() => call.value && !priorRevocations(props.trace, call.value).length && !tokenRejected.value
  ? data.value?.condition : null);
async function checkAudit() {
  if (!call.value || !rejected.value || checking.value) return;
  checking.value = true;
  try { finding.value = await inspectDenial(props.trace, call.value, controller.signal, api.get); }
  catch { if (!controller.signal.aborted) finding.value = {kind: "unavailable"}; }
  finally { checking.value = false; }
}
const NAMES: Record<Key, string> = { human: "Persona", ceiling: "Techo del agente", agent: "Agente", rar: "RAR" };
const NOTES: Record<Key, string> = {
  human: "Políticas asignadas a la persona y a sus grupos en Vault.",
  ceiling: "Límite del agente registrado cuando actúa en nombre de la persona.",
  agent: "Políticas propias de la entidad del agente.",
  rar: "Rutas y capacidades incluidas en authorization_details del token de esta ejecución.",
};
const RAR_STATUS = {
  recorded: "RAR registrado en el token de esta ejecución.",
  missing: "El token de esta ejecución carece del campo authorization_details.",
  unavailable: "No se pudo asociar el RAR de esta ejecución con la persona y el agente.",
  unsupported: "El RAR incluye un tipo o alcance que la serie no evalúa.",
};

async function load() {
  error.value = "";
  try {
    data.value = await api.get(`/api/traces/${encodeURIComponent(props.trace.traceId)}/steps/${encodeURIComponent(props.stepId)}/intersection`, controller.signal);
  } catch (e) {
    if (!controller.signal.aborted) error.value = (e instanceof ApiError && e.message) || t("No se pudieron leer las políticas de este paso.");
  }
}
onMounted(() => { dialog.value?.showModal(); load(); checkAudit(); });
onBeforeUnmount(() => controller.abort());

const figure = computed(() => {
  const applies = (key: Key) => data.value?.layers.some(l => l.key === key) ? "applied" as const : "unused" as const;
  return { mode: data.value?.mode || "obo" as const, layers: { human: applies("human"), ceiling: applies("ceiling"),
    agent: applies("agent"), rar: data.value?.rar_status === "recorded" ? applies("rar") : "unknown" as const } };
});
const readable = (layer: Layer) => layer.readable && (layer.key !== "rar" || data.value?.rar_status === "recorded");
const complete = computed(() => !!data.value?.layers.length && data.value.rar_status === "recorded" && data.value.layers.every(readable));
const standingKnown = computed(() => !!data.value?.layers.some(l => l.key !== "rar") && data.value.layers.filter(l => l.key !== "rar").every(readable));
const hasRar = computed(() => data.value?.layers.some(l => l.key === "rar"));
const standingLabel = computed(() => (data.value?.layers || []).filter(l => l.key !== "rar").map(l => t(NAMES[l.key])).join(" ∩ "));
const date = new Intl.DateTimeFormat(locale(pageLang()), { dateStyle: "medium", timeStyle: "medium" });
function matches(layer: Layer, policy: Policy, rule: Rule) {
  return layer.request.sources.some(source => source.policy === policy.name && source.path === rule.path);
}
function verdict(value: boolean | null) {
  if (value === null) return t("Indeterminado");
  return t(value ? "Permitido" : "Denegado");
}
function tone(value: boolean | null) {
  return value === null ? "neutral" : (value ? "yes" : "no");
}
</script>

<template>
  <dialog ref="dialog" class="card vd" aria-labelledby="vault-decision-title" @close="emit('close', dialog?.returnValue === 'audit')">
    <header class="vd-head">
      <div>
        <span v-if="data" class="label">{{ t('Paso {step}', {step: data.number}) }} · {{ t(data.title) }}</span>
        <h2 id="vault-decision-title" class="display vd-title">{{ t('Cómo decide Vault') }}</h2>
      </div>
      <form method="dialog" class="row"><button class="btn btn-sm" autofocus>{{ t('Cerrar') }}</button>
        <button v-if="hasEvidence" class="btn btn-sm" value="audit">{{ t('Ver auditoría de este paso') }}</button>
      </form>
    </header>
    <section v-if="rejected" class="vd-audit stack" aria-live="polite">
      <span class="label">{{ t('Auditoría de Vault') }}</span>
      <p v-if="checking" role="status">{{ t('Buscando los eventos de esta llamada…') }}</p>
      <template v-else-if="finding?.kind === 'revoked'">
        <h3 class="ui">{{ t('Token revocado') }}</h3>
        <p>{{ t('Vault aceptó la revocación en el paso {step}. El emisor y el identificador de esa revocación coinciden con los del JWT que Vault rechazó en esta llamada.', {step: finding.step}) }}</p>
        <details><summary>{{ t('Ver la correlación') }}</summary>
          <dl class="small"><dt>iss ↔ issuer</dt><dd><code>{{ finding.issuer }}</code></dd>
            <dt>jti ↔ unique_id</dt><dd><code>{{ finding.jti }}</code></dd>
            <dt>{{ t('Revocación') }} · request_id</dt><dd><code>{{ finding.revokeId }}</code></dd>
            <dt>HTTP {{ call?.http_status }} · request_id</dt><dd><code>{{ finding.deniedId }}</code></dd></dl>
          <a :href="'/trazas?id=' + encodeURIComponent(trace.traceId) + '&llamada=' + encodeURIComponent(finding.stepId) + '&auditoria=1'">{{ t('Ver la revocación en la traza') }}</a>
        </details>
      </template>
      <template v-else-if="finding?.kind === 'invalid'">
        <h3 class="ui">{{ t('Token no válido') }}</h3>
        <p>{{ t('Vault registró este motivo para la petición') }} · <code>invalid token</code></p>
      </template>
      <p v-else-if="finding?.kind === 'reason'">{{ t('Vault registró este motivo para la petición') }} · <code>{{ finding.error }}</code></p>
      <p v-else-if="finding?.kind === 'unspecified'">{{ t('Los eventos correlacionados de esta traza no identifican una causa concreta del rechazo.') }}</p>
      <div v-else class="row"><p>{{ t('No se pudo confirmar el motivo con la auditoría de Vault.') }}</p>
        <button type="button" class="btn btn-sm" @click="checkAudit">{{ t('Volver a consultar') }}</button></div>
    </section>
    <div v-if="error" class="stack"><p class="notice notice-warn" role="alert">{{ error }}</p>
      <div><button class="btn btn-sm" type="button" @click="load">{{ t('Volver a consultar') }}</button></div></div>
    <p v-else-if="!data" role="status">{{ t('Consultando las políticas en Vault…') }}</p>
    <template v-else>
      <section class="vd-summary">
        <PermissionLayers class="vd-figure" plain :layers="figure" :http-status="data.http_status" />
        <div class="stack vd-request">
          <h3 class="ui">{{ t(call?.source === 'serie-ciba' ? 'Aprobación del Validador' : data.mode === 'obo' ? 'Delegación en nombre de la persona' : 'Agente autónomo') }}</h3>
          <code class="vd-path">{{ data.request.method }} {{ data.request.path }}</code>
          <p v-if="data.request.required.length">{{ t('Capacidad necesaria') }} · {{ data.request.required.join(t(' o ')) }}</p>
          <p>{{ t(call?.source === 'serie-ciba' ? 'Vault evalúa la identidad del Validador, el techo de serie-ciba y el RAR de la aprobación.' : data.mode === 'obo' ? 'La capacidad debe estar presente en los permisos de la persona, el techo del agente y el RAR del token delegado.' : 'Vault evalúa las políticas propias del agente y el RAR de su token.') }}</p>
          <div class="row vd-verdicts">
            <span class="verdict" :class="tone(data.observed)">
              <strong>{{ t('Respuesta observada de Vault') }}</strong>{{ verdict(data.observed) }}<template v-if="data.http_status != null"> · HTTP {{ data.http_status }}</template>
            </span>
            <span class="verdict" :class="tone(data.computed)">
              <strong>{{ t('Intersección de las políticas y el RAR') }}</strong>{{ data.computed === true ? t('Concede la capacidad solicitada.') : verdict(data.computed) }}
            </span>
          </div>
          <p v-if="data.blocking.length" class="small">{{ t('La capacidad falta en {layers}.', {layers: data.blocking.map(k => t(NAMES[k])).join(t(' y '))}) }}</p>
          <p class="small">{{ t(RAR_STATUS[data.rar_status]) }}</p>
          <p v-if="data.checked_at" class="small">{{ t('Políticas consultadas el {date}.', {date: date.format(new Date(data.checked_at))}) }}</p>
          <p v-if="data.request_id" class="small request-id">{{ t('Petición de Vault') }} · <code>{{ data.request_id }}</code></p>
          <p v-if="exerciseCondition" class="notice">{{ t(exerciseCondition) }}</p>
          <div v-if="data.parameters && Object.keys(data.parameters).length" class="stack">
            <h4 class="ui">{{ t('Restricciones de parámetros del RAR') }}</h4>
            <dl class="param-list">
              <template v-for="(value, key) in data.parameters" :key="key"><dt><code>{{ key }}</code></dt><dd><code class="break">{{ JSON.stringify(value) }}</code></dd></template>
              <dt>{{ t('Campos presentes en la petición') }}</dt><dd><code>{{ data.parameter_names?.join(', ') || t('Ninguno') }}</code></dd>
            </dl>
          </div>
          <p v-if="data.agrees === false && !checking && !tokenRejected && finding?.kind !== 'reason'" class="notice notice-warn">{{ t('El cálculo actual difiere de la respuesta observada durante la ejecución.') }}</p>
        </div>
      </section>
      <h3 class="ui">{{ t('Reglas que intervienen') }}</h3>
      <section v-if="data.layers.length" class="vd-layers">
        <template v-for="(layer, index) in data.layers" :key="layer.key">
          <span v-if="index" class="vd-op" aria-hidden="true">∩</span>
          <article class="vd-layer" :class="'is-' + layer.key">
            <header><span class="label">{{ t(NAMES[layer.key]) }}</span><strong class="break">{{ layer.identity }}</strong>
              <span class="small">{{ t(NOTES[layer.key]) }}</span></header>
            <p v-if="!readable(layer)" class="match">{{ t('Indeterminado') }}. {{ t(layer.message) }}</p>
            <p v-else class="match" :class="{no: !layer.request.allows}">
              {{ t(layer.request.allows ? 'Concede la capacidad solicitada.' : layer.request.denied ? 'Una regla deny cubre la ruta.' : 'La capa no concede la capacidad solicitada.') }}
            </p>
            <p v-if="layer.key === 'agent' && layer.readable && !layer.policies.length" class="small">{{ t('ACL vacía. Esta identidad no tiene reglas propias que concedan acceso a los datos del laboratorio.') }}</p>
            <div v-for="policy in layer.policies" :key="policy.name" class="vd-policy">
              <strong><code class="policy-name break">{{ policy.name }}</code></strong>
              <span v-if="policy.source" class="small">{{ t(policy.source) }}</span>
              <p v-if="!policy.available" class="small">{{ t('Contenido de la política no disponible.') }}</p>
              <p v-else-if="!policy.rules.length" class="small">{{ t('Sin reglas de ruta registradas.') }}</p>
              <ul v-else class="rules">
                <li v-for="(rule,i) in policy.rules" :key="i" :class="{ hit: matches(layer, policy, rule) }">
                  <code class="break">{{ rule.path }}</code><span class="cap">{{ rule.capabilities.join(', ') }}</span>
                  <span v-if="matches(layer, policy, rule)" class="small">{{ t('Coincide con esta ruta') }}</span>
                </li>
              </ul>
              <details v-if="layer.key !== 'rar' && policy.available && policy.hcl">
                <summary>{{ t('Ver ACL en formato HCL') }}</summary><pre tabindex="0"><code>{{ policy.hcl }}</code></pre>
              </details>
            </div>
          </article>
        </template>
      </section>
      <p v-for="other in data.others" :key="other.key" class="small vd-other">
        <strong>{{ t(NAMES[other.key]) }} · {{ other.identity }}</strong> · {{ t(other.key === 'agent' ? 'Sus políticas propias quedan fuera de esta delegación.' : 'Capa inactiva en esta ejecución.') }}
      </p>
      <section v-if="data.rows.length" class="stack">
        <h3 id="vault-acl-heading" class="ui">{{ t('ACL resultante de la intersección') }}</h3>
        <div class="table-wrap" role="region" aria-labelledby="vault-acl-heading" tabindex="0">
          <table class="table vd-table">
            <thead><tr><th scope="col">{{ t('Ruta de Vault') }}</th>
              <th v-for="layer in data.layers" :key="layer.key" scope="col" :class="'is-' + layer.key"><span class="swatch" aria-hidden="true"></span>{{ t(NAMES[layer.key]) }}</th>
              <th v-if="hasRar && data.layers.length > 2" scope="col">{{ standingLabel }}</th>
              <th scope="col">{{ t('Intersección con el RAR') }}</th></tr></thead>
            <tbody><tr v-for="row in data.rows" :key="row.path" :class="{requested:row.requested}">
              <th scope="row"><code class="break">{{ row.path }}</code><span v-if="row.requested" class="pill pill-accent">{{ t('Ruta del paso') }}</span></th>
              <td v-for="layer in data.layers" :key="layer.key">
                <span v-if="!readable(layer)">{{ t('Indeterminado') }}</span>
                <span v-else-if="row.cells[layer.key]?.denied" class="cap deny">{{ t('deny') }}</span>
                <span v-else>{{ row.cells[layer.key]?.capabilities.join(', ') || t('Ninguna') }}</span>
              </td>
              <td v-if="hasRar && data.layers.length > 2">{{ standingKnown ? row.standing.join(', ') || t('Ninguna') : t('Indeterminado') }}</td>
              <td class="result"><strong>{{ complete ? row.result.join(', ') || t('Ninguna') : t('Indeterminado') }}</strong></td>
            </tr></tbody>
          </table>
        </div>
      </section>
    </template>
  </dialog>
</template>

<style scoped>
.vd { width: min(78rem, 96vw); max-height: 92vh; overflow: auto; color: var(--c-text); padding: var(--space-6); }
.vd::backdrop { background: color-mix(in srgb, var(--c-bg) 72%, transparent); }
.vd > * + * { margin-top: var(--space-6); }
.vd-head { display: flex; align-items: flex-start; justify-content: space-between; gap: var(--space-4); }
.vd-title { font-size: var(--type-scale-xl); line-height: var(--type-leading-snug); }
.vd-summary { display: grid; grid-template-columns: minmax(14rem, 20rem) minmax(0, 1fr); gap: var(--space-6); align-items: center; }
.vd-request { gap: var(--space-2); min-width: 0; }
.vd-audit { border-inline-start: 3px solid var(--color-accent); padding: var(--space-3) var(--space-4); background: var(--c-surface-2); border-radius: var(--radius-sm); gap: var(--space-1); }
.vd-audit summary { cursor: pointer; }
.vd-audit dl { margin: var(--space-2) 0; display: grid; grid-template-columns: auto minmax(0,1fr); gap: var(--space-1) var(--space-3); overflow-wrap: anywhere; }
.vd-path { font-size: var(--type-scale-sm); overflow-wrap: anywhere; color: var(--c-text); }
.vd-verdicts { gap: var(--space-2); flex-wrap: wrap; }
.verdict { padding: var(--space-2) var(--space-3); border: 1px solid transparent; border-radius: var(--radius-sm); font-size: var(--type-scale-xs); }
.verdict strong { display: block; font-weight: 400; color: var(--c-text-2); }
.verdict.yes { border-color: var(--color-ok); }
.verdict.no { border-color: var(--color-danger); }
.cap {
  display: inline-block; padding: 0 var(--space-2); border-radius: var(--radius-sm); background: var(--c-surface-2);
  font-family: var(--font-mono), ui-monospace, monospace; font-size: var(--type-scale-xs); color: var(--c-text); white-space: nowrap;
}
.cap.ok { background: color-mix(in srgb, var(--color-ok) 14%, transparent); }
.cap.deny { color: var(--color-danger); }
.vd-layers { display: flex; align-items: stretch; gap: var(--space-2); }
.vd-op { align-self: center; font-size: var(--type-scale-xl); color: var(--c-text-2); }
.vd-layer {
  flex: 1 1 0; min-width: 0; display: flex; flex-direction: column; gap: var(--space-3); padding: var(--space-4);
  border: 1px solid transparent; border-top: 3px solid var(--layer); border-radius: var(--radius-md);
  background: color-mix(in srgb, var(--layer) 5%, var(--c-surface));
}
.vd-layer header { display: flex; flex-direction: column; gap: 2px; }
.is-human { --layer: var(--layer-human); }
.is-ceiling { --layer: var(--layer-ceiling); }
.is-agent { --layer: var(--layer-agent); }
.is-rar { --layer: var(--layer-rar); }
.match { margin: 0; font-size: var(--type-scale-xs); font-weight: var(--type-weight-ui); }
.match.no { color: var(--color-danger); }
.vd-policy { display: flex; flex-direction: column; gap: var(--space-1); padding-top: var(--space-2); border-top: 1px solid var(--c-border); }
.policy-name { font-size: var(--type-scale-xs); font-weight: var(--type-weight-ui); color: var(--c-text); }
.rules { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 2px; }
.rules li { display: flex; align-items: baseline; justify-content: space-between; gap: var(--space-2); padding: 2px var(--space-2); border-radius: var(--radius-sm); }
.rules code { font-size: var(--type-scale-xs); color: var(--c-text-2); min-width: 0; }
.rules li.hit { background: color-mix(in srgb, var(--layer) 18%, transparent); box-shadow: inset 2px 0 0 var(--layer); }
.rules li.hit code { color: var(--c-text); }
.vd-other { margin-top: var(--space-2); }
.vd-table th, .vd-table td { vertical-align: middle; font-size: var(--type-scale-xs); }
.vd-table th[scope="row"] { display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap; font-weight: 400; }
.vd-table code { color: var(--c-text); }
.vd-table .swatch { display: inline-block; width: 0.6rem; height: 0.6rem; margin-right: var(--space-2); border-radius: 50%; background: var(--layer); }
.vd-table tr.requested { background: var(--c-surface-2); }
.vd-table tr.empty:not(.requested) code { color: var(--c-text-2); }
.none { color: var(--c-text-2); }
.vd pre { white-space: pre-wrap; overflow-wrap: anywhere; max-height: 18rem; margin-top: var(--space-2); }
.vd .table-wrap { min-width: 0; overflow-x: auto; }
.vd .table { min-width: 44rem; }
.vd .match { min-height: 1.4em; }
.vd-layer .rules li { flex-wrap: wrap; }
.vd .verdict.neutral { background: var(--c-surface-2); }
.vd .request-id { overflow-wrap: anywhere; }
.vd-close { margin-top: var(--space-4); text-align: right; }
@media (max-width: 900px) {
  .vd { padding: var(--space-4); }
  .vd-summary { grid-template-columns: minmax(0, 1fr); }
  .vd-layers { flex-direction: column; }
  .vd-figure { max-width: 16rem; justify-self: center; }
}
</style>
