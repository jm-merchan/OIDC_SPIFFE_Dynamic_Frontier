<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { api, ApiError } from "../../lib/api";
import { current, routes } from "../../lib/frontier";
import { t } from "../../lib/i18n";
import { notifyActivity } from "../../lib/session";
import ModelMenu from "../chat/ModelMenu.vue";
import ServiceIcon from "../ServiceIcon.vue";

type Phase = "classifier" | "agent";
interface Step {
  phase: Phase; target: string; detail: string; operation: string;
  step_id?: string; http?: number | null; duration_ms?: number; prompt?: string; answer?: string;
  message?: string; token_hash?: string; scope?: string; agent_name?: string; ttl?: number;
}
interface Report {
  route: string; trace: string; ok: boolean; phases: Record<Phase, boolean>; steps: Step[];
}
const props = defineProps<{models: Record<string, string>; reports: Record<string, Report>}>();
const emit = defineEmits<{report: [result: Report]}>();
const running = defineModel<boolean>("running", {required: true});
const chosen = ref(new URLSearchParams(location.search).get("ruta") || current.value.id);
const error = ref("");
const failedTrace = ref("");
const route = computed(() => routes.find(r => r.id === chosen.value && props.models[r.id]) || routes.find(r => props.models[r.id])!);
const providers = computed(() => routes.map(r => ({
  id: r.id, label: r.label, hint: r.method, configured: Boolean(props.models[r.id]), selected: r.id === route.value.id,
})));
const provider = computed(() => route.value.id.split("-")[0]);
const lease = computed(() => provider.value === "xai");
const spiffe = computed(() => route.value.id.endsWith("-spiffe"));
const report = computed(() => running.value || error.value ? null : props.reports["llm-permisos/" + route.value.id]);
const phases: Phase[] = ["classifier", "agent"];
const extra = computed(() => lease.value ? "GET /v1/models" : "GET /v1/files?limit=1");
const post = computed(() => provider.value === "claude" ? "POST /v1/messages" : "POST /v1/chat/completions");
const role = (phase: Phase) => "serie-llm-" + provider.value + (phase === "classifier" ? "-classifier" : "");
const service = (target: string) => target === "verify" ? "IBM Verify" : target === "vault" ? "Vault" : route.value.label;

function planned(phase: Phase): Step[] {
  const name = role(phase);
  const mint = lease.value ? "GET /v1/xai/creds/lumen" + (phase === "classifier" ? "-classifier" : "")
    : spiffe.value ? "POST /v1/spiffe/role/" + name + "/mintjwt" : "GET /v1/identity/oidc/token/" + name;
  const flow = [
    {phase, target: "verify", operation: "RAR", detail: "POST /oauth2/token"},
    {phase, target: "vault", operation: t("Emisión"), detail: mint},
  ];
  if (!lease.value) {
    flow.push({phase, target: "vault", operation: "JWKS",
      detail: "GET /v1/serie/" + (spiffe.value ? "spiffe" : "identity/oidc") + "/.well-known/keys"});
    flow.push({phase, target: provider.value, operation: t("Canje"),
      detail: provider.value === "claude" ? "POST /v1/oauth/token" : "POST /oauth/token"});
  }
  flow.push({phase, target: provider.value, operation: t("Inferencia"), detail: post.value},
    {phase, target: provider.value, operation: t("Consulta adicional"), detail: extra.value});
  return flow;
}

const flows = computed(() => phases.map(phase => {
  const steps = report.value ? report.value.steps.filter(s => s.phase === phase) : planned(phase);
  return {phase, steps, allowed: steps.find(s => s.detail === post.value), other: steps.find(s => s.detail === extra.value)};
}));

function responseLabel(step: Step) {
  if (step.http === null) return t("Sin respuesta");
  if (step.http && step.http >= 400) return "";
  if (step.target === "verify") return "JWT · RAR";
  if (step.target === "vault") {
    if (step.detail.endsWith("/keys")) return t("Claves públicas");
    return lease.value ? "API key · lease" : spiffe.value ? "JWT-SVID" : "JWT · OIDC";
  }
  if (step.detail.endsWith("/oauth/token")) return t("Token de acceso");
  return step.answer || "";
}

watch(chosen, id => {
  error.value = ""; failedTrace.value = "";
  const url = new URL(location.href);
  url.searchParams.set("ruta", id);
  history.replaceState(null, "", url.pathname + url.search);
});

async function run() {
  if (running.value) return;
  error.value = ""; failedTrace.value = ""; running.value = true;
  notifyActivity();
  try {
    emit("report", await api.post("/api/laboratorio/llm-permisos", {route: route.value.id}));
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : t("No se pudo completar la petición al laboratorio.");
    if (e instanceof ApiError) failedTrace.value = e.data?.trace || "";
  } finally { running.value = false; notifyActivity(); }
}
</script>

<template>
  <article class="card stack provider-lab">
    <div class="row heading">
      <h2 class="ui">{{ t('Permisos del LLM Provider') }}</h2>
      <ModelMenu :providers="providers" :model="route.method" :busy="running" @choose="chosen = $event"/>
    </div>
    <p>{{ t('El clasificador y el agente obtienen credenciales independientes. Cada uno pide al modelo que responda «OK» y reutiliza su credencial para intentar otra operación.') }}</p>
    <div class="row">
      <button type="button" class="btn btn-accent" :disabled="running" @click="run">{{ t(running ? 'Prueba en curso…' : 'Ejecutar prueba') }}</button>
      <span class="small muted" role="status">{{ props.models[route.id] }} · {{ t('Dos inferencias de pago por ejecución.') }}</span>
    </div>
    <p v-if="error" class="notice notice-warn" role="alert">{{ error }}
      <a v-if="failedTrace" :href="'/trazas?id=' + failedTrace">{{ t('Abrir traza') }}</a>
    </p>
  </article>
  <figure class="card stack permissions-flow" :aria-busy="running">
    <figcaption class="row heading" aria-live="polite">
      <h2 class="ui">{{ t(report ? 'Flujo de la última ejecución' : 'Recorrido previsto') }}</h2>
      <span class="small muted">{{ route.label }} · {{ route.method }}</span>
      <a v-if="report" class="btn btn-sm" :href="'/trazas?id=' + report.trace">{{ t('Abrir traza') }} →</a>
    </figcaption>
    <p v-if="report" class="small">{{ t('Abre cualquier flecha para inspeccionar la petición y la respuesta. Compara la huella SHA-256 de las dos últimas llamadas de cada fase.') }}</p>
    <p v-else class="small">{{ t('Se espera que el LLM Provider permita la inferencia y deniegue la consulta') }} <code>{{ extra }}</code>.</p>
    <p v-if="lease" class="small muted">{{ t('El plugin de xAI crea la clave dentro de Vault. Lumen recibe la clave con su lease.') }}</p>
    <div class="phases" :class="{aligned: !report || report.ok}" :style="{'--rows': flows[0].steps.length + 1}">
      <section v-for="({phase, steps, allowed, other}, n) in flows" :key="phase" :data-phase="phase">
        <header>
          <div class="row heading">
            <h3 class="ui">0{{ n + 1 }} · {{ t(phase === 'classifier' ? 'Clasificador' : 'Agente') }}</h3>
            <span v-if="report" class="outcome" :class="{warn: !report.phases[phase]}">
              {{ t(report.phases[phase] ? 'Límite confirmado' : 'Revisar resultado') }}
            </span>
          </div>
          <code>{{ steps[0]?.agent_name || role(phase) }}</code>
          <div v-if="report" class="summary">
            <span>{{ t('Inferencia') }} <b>{{ allowed?.http || '—' }}</b></span>
            <span>{{ t('Consulta adicional') }} <b>{{ other?.http || '—' }}</b></span>
          </div>
        </header>
        <ol>
          <li v-for="(step, i) of steps" :key="step.step_id || i">
            <component :is="step.step_id ? 'a' : 'div'" class="exchange"
              :href="step.step_id && report ? '/trazas?id=' + report.trace + '&llamada=' + step.step_id : undefined">
              <span class="actor"><ServiceIcon service="lumen"/>Lumen</span>
              <div class="path">
                <strong>{{ step.operation }}<template v-if="step.prompt"> · «{{ step.prompt }}»</template></strong>
                <code>{{ step.detail }}</code>
                <span class="arrow" aria-hidden="true"></span>
                <span v-if="step.http !== null" class="arrow reply" aria-hidden="true"></span>
                <span class="response">
                  <b v-if="step.http" :class="step.http >= 400 ? 'denied' : 'success'">HTTP {{ step.http }}</b>
                  <span>{{ responseLabel(step) }}</span>
                  <span v-if="step.duration_ms != null" class="timing">{{ step.duration_ms }} ms ↗</span>
                </span>
                <code v-if="step.token_hash && (step === allowed || step === other)">SHA-256 · {{ step.token_hash }}…</code>
                <code v-else-if="step.scope">{{ step.scope }}</code>
                <code v-else-if="step.target === 'vault' && step.ttl">TTL · {{ step.ttl }} s</code>
              </div>
              <span class="actor"><ServiceIcon :service="step.target"/>{{ service(step.target) }}</span>
              <div v-if="step.message" class="diagnostic">
                <strong>{{ t('Mensaje de {provider}', {provider: service(step.target)}) }}</strong>
                <p lang="en">{{ step.message }}</p>
              </div>
              <p v-else-if="step.http && step.http >= 400" class="diagnostic">{{ t('Sin mensaje de error publicable.') }}</p>
            </component>
          </li>
        </ol>
        <p v-if="report && !report.phases[phase]" class="notice notice-warn small">
          {{ t(other?.http === 200 ? 'El LLM Provider también permitió la consulta adicional. Se omitió el contenido.' : 'No se pudo confirmar el límite con esta credencial. Revisa la traza.') }}
        </p>
      </section>
    </div>
    <p v-if="report && provider === 'openai' && flows.some(f => f.other?.http === 401 && report?.phases[f.phase])" class="small">
      {{ t('OpenAI indica que falta un scope. La inferencia anterior con la misma credencial devolvió 200. Un 401 por sí solo no confirma el límite.') }}
    </p>
  </figure>
</template>

<style scoped>
.provider-lab,.permissions-flow { min-width:0; margin:0; }
.heading { justify-content:space-between; }
.heading h2 { font-size:var(--type-scale-lg); }
.heading h3 { font-size:var(--type-scale-base); }
.heading :deep(.menu) { top:calc(100% + var(--space-2)); bottom:auto; }
.phases { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:var(--space-4); }
section { border:1px solid var(--c-border); border-radius:var(--radius-md); min-width:0; }
header { background:var(--c-bg); border-radius:var(--radius-md) var(--radius-md) 0 0; padding:var(--space-4); }
code,.timing,.outcome { font-size:var(--type-scale-xs); color:var(--c-text-2); overflow-wrap:anywhere; }
code { font-family:var(--font-mono),monospace; }
.outcome,.success { color:var(--color-http-success); font-weight:var(--type-weight-ui); }
.denied,.warn { color:var(--color-http-forbidden); }
.summary { display:flex; flex-wrap:wrap; gap:var(--space-1) var(--space-4); margin-top:var(--space-2); font-size:var(--type-scale-sm); }
.summary b { font-family:var(--font-mono); }
ol { list-style:none; margin:0; padding:0; }
li+li { border-top:1px solid var(--c-border); }
.exchange { display:grid; grid-template-columns:3.5rem minmax(0,1fr) 4rem; align-items:center; gap:var(--space-2);
  padding:var(--space-3); text-decoration:none; text-align:center; font-size:var(--type-scale-sm); color:inherit; }
a.exchange:hover,a.exchange:focus-visible { background:var(--c-bg); border-radius:var(--radius-md); }
.actor,.path { display:grid; gap:var(--space-1); justify-items:center; line-height:1.35; }
.actor { font-size:var(--type-scale-xs); font-weight:var(--type-weight-ui); }
.arrow { width:100%; position:relative; border-top:1px solid; margin-block:var(--space-1); }
.arrow::after { content:""; position:absolute; right:0; top:-4px; border-block:3.5px solid transparent; border-left:7px solid; }
.reply { transform:rotate(180deg); border-top-style:dashed; color:var(--c-text-2); }
.response { display:flex; justify-content:center; align-items:baseline; gap:0 var(--space-2); flex-wrap:wrap; }
.diagnostic { grid-column:1/-1; text-align:left; overflow-wrap:anywhere; padding:var(--space-3); border-radius:var(--radius-sm);
  background:color-mix(in srgb,var(--color-accent) 8%,var(--c-surface)); }
.diagnostic strong { color:var(--color-http-forbidden); }
.diagnostic p { font:var(--type-scale-xs)/1.55 var(--font-mono),monospace; margin:var(--space-1) 0 0; }
@supports (grid-template-rows:subgrid) {
  @media(min-width:941px) {
    .aligned section,.aligned ol { display:grid; grid-template-rows:subgrid; row-gap:0; }
    .aligned section { grid-row:1 / span var(--rows); }
    .aligned ol { grid-row:2 / -1; }
    .aligned li { display:grid; }
  }
}
@media(max-width:940px) { .phases { grid-template-columns:minmax(0,1fr); } }
@media(max-width:640px) {
  .heading :deep(.menu) { left:0; right:auto; }
  .exchange { grid-template-columns:3rem minmax(0,1fr) 3rem; padding:var(--space-2); }
}
</style>
