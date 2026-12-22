<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { api, ApiError } from "../../lib/api";
import { t } from "../../lib/i18n";
import { loadSession, notifyActivity } from "../../lib/session";
import { isRegistryCase, registryCases, type RegistryCase } from "../../lib/registryLab";
import { isRarCase, rarCases, sqlCases, type RarCase, type Comparison } from "../../lib/delegatedLab";
import CibaApproval from "./CibaApproval.vue";
import LabDisclosure from "./LabDisclosure.vue";
import LabArchitecture from "./LabArchitecture.vue";
import TaskAgentPanel from "./TaskAgentPanel.vue";
import LabPermissions from "./LabPermissions.vue";

// Only the Dynamic Frontier overlay supplies these components and their APIs.
const revocationLab = import.meta.glob("./*RevocationLab.vue", { eager: true, import: "default" })["./RevocationLab.vue"];
const providerLab = import.meta.glob("./*ProviderPermissionsLab.vue", { eager: true, import: "default" })["./ProviderPermissionsLab.vue"];
const providerModels = ref<Record<string, string>>({});
const inference = ref<Record<string, string>>({});
const llmCases = {
  "llm-permisos": {title:"Permisos del LLM Provider", goal:"", expected:[]},
  "llm-baja": {title:"Desregistrar el agente", goal:"", expected:[]},
  "llm-oauth": {title:"Revocar el token OAuth", goal:"", expected:[]},
};

const autonomousCases = {
  autonomo: {
    title: "Agente autónomo",
    goal: "Comprueba los permisos del agente sobre dos secretos KV existentes.",
    expected: ["La política del agente permite leer el primer secreto (HTTP 200).", "Vault deniega la lectura del secreto restringido (HTTP 403)."],
  },
  rar: {
    title: "Parámetros del RAR",
    goal: "Compara las mismas peticiones de cifrado a Transit con distintos detalles de autorización (RAR).",
    expected: ["Si key_version es obligatorio, omitirlo devuelve 403.", "Si la lista admite solo la versión 1, pedir la versión automática (0) devuelve 403.", "Si el RAR prohíbe batch_input, el cifrado individual funciona y el cifrado por lotes devuelve 403."],
  },
  revocacion: {
    title: "Revocación de un token",
    goal: "Sigue dos tokens vigentes del mismo agente. El laboratorio revoca A y conserva B como control.",
    expected: ["Los tokens A y B tienen acceso inicial.", "Tras revocar A, Vault rechaza sus llamadas.", "El token B conserva su acceso."],
  },
  deshabilitar: {
    title: "Deshabilitar la entidad",
    goal: "Observa cómo cambia el acceso del mismo token al deshabilitar y reactivar la entidad dedicada.",
    expected: ["El token funciona con la entidad activa.", "Vault deniega el acceso mientras la entidad está deshabilitada.", "El mismo token vuelve a funcionar al reactivar la entidad."],
  },
  eliminar: {
    title: "Eliminar la entidad",
    goal: "Comprueba el efecto de eliminar la entidad dedicada y restaurarla, usando el mismo token.",
    expected: ["El token funciona con la entidad registrada.", "La llamada falla tras eliminar la entidad.", "Tras la restauración, el mismo token recupera el acceso."],
  },
} as const;
const scenarios = { ciba:{title:"Aprobar una solicitud con Verify",goal:"",expected:[]}, ...autonomousCases, ...registryCases, ...rarCases, ...sqlCases, ...llmCases };
type Scenario = keyof typeof scenarios;
type AutonomousCase = keyof typeof autonomousCases;
type Family = keyof typeof families;

const families = {
  autonomous: { title: "Identidad autónoma", cases: Object.keys(autonomousCases) as AutonomousCase[] },
  registry: { title: "Registro y delegación (OBO)", cases: Object.keys(registryCases) as RegistryCase[] },
  rar: { title: "RAR delegado", cases: Object.keys(rarCases) as RarCase[] },
  sql: { title: "Credenciales SQL", cases: ["revocacion-sql"] as const },
  provider: { title: "Permisos del LLM Provider", cases: ["llm-permisos"] as const },
  llm: { title: "Revocaciones LLM", cases: ["llm-baja", "llm-oauth"] as const },
  ciba: {title:"Aprobación CIBA", cases:["ciba"] as const},
};
const cibaReady = ref(false);
const cibaStatus = ref("");
const familyKeys = computed(() => (Object.keys(families) as Family[]).filter(key =>
  key === "provider" ? Boolean(providerLab && Object.keys(providerModels.value).length) :
  key === "llm" ? Boolean(revocationLab && Object.keys(inference.value).length) : key !== "ciba" || cibaReady.value));
const requested = new URLSearchParams(location.search).get("caso");
const initial: Scenario = requested && Object.hasOwn(scenarios, requested) ? requested as Scenario : "autonomo";
interface Result {
  ok: boolean;
  trace: string;
  steps: {operation: string; expected: number; http: number | null; protocol?: string; expected_label?: string; received_label?: string; ok: boolean; step_id?: string}[];
}

const selected = ref<Scenario>(initial);
const family = computed<Family>(() => {
  if (selected.value === "llm-permisos") return "provider";
  if (Object.hasOwn(llmCases, selected.value)) return "llm";
  if (selected.value === "ciba") return "ciba";
  if (isRegistryCase(selected.value)) return "registry";
  if (isRarCase(selected.value)) return "rar";
  return selected.value === "revocacion-sql" ? "sql" : "autonomous";
});
const sessionName = ref("");
const sessionAgent = ref("");
const sessionAgentLabel = ref("");
const needsReaderLogin = ref(false);
const readerOnly = computed(() => isRegistryCase(selected.value) || selected.value === "revocacion-sql");
const loginRequired = computed(() => readerOnly.value && (needsReaderLogin.value || Boolean(sessionAgent.value && sessionAgent.value !== "legacy")));
const comparison = ref<Comparison>();
function readPermissions(value: {scenario: string; comparison?: Comparison; login_required?: boolean} | null) {
  if (value && value.scenario !== selected.value) return;
  needsReaderLogin.value = Boolean(value?.login_required);
  comparison.value = value?.comparison;
}
const expectedOpen = ref(true);
const resultOpen = ref(true);
const lastChoice: Record<Family, Scenario> = { provider: "llm-permisos", llm: "llm-baja", ciba: "ciba", autonomous: "autonomo", registry: "registro-deshabilitar", rar: "rar-permitidos", sql: "revocacion-sql" };
function choose(id: Scenario) {
  if (selected.value === id) return;
  lastChoice[family.value] = selected.value;
  comparison.value = undefined; needsReaderLogin.value = false;
  cibaStatus.value = "";
  selected.value = id;
  const url = new URL(location.href);
  url.searchParams.set("caso", id);
  url.hash = "";
  history.replaceState(null, "", url.pathname + url.search);
}
function moveFamily(event: KeyboardEvent) {
  if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
  event.preventDefault();
  const keys = familyKeys.value;
  const previous = keys.indexOf(family.value);
  const next = event.key === "Home" ? keys[0] : event.key === "End" ? keys[keys.length - 1]
    : keys[(previous + (event.key === "ArrowRight" ? 1 : -1) + keys.length) % keys.length];
  choose(lastChoice[next]);
  document.getElementById("family-" + next)?.focus();
}
const scenario = computed(() => scenarios[selected.value]);
const results = ref<Partial<Record<Scenario | "tareas" | `llm-permisos/${string}`, Result>>>({});
const result = computed(() => results.value[selected.value]);
const loading = ref(true);
const running = ref(false);
const signedOut = ref(false);
const authenticated = ref(false);
const errors = ref<Partial<Record<Scenario, string>>>({});
const historyError = ref("");
function signOut() {
  authenticated.value = false; sessionName.value = ""; comparison.value = undefined; signedOut.value = true; results.value = {}; errors.value = {}; historyError.value = "";
}
function authChanged(event: Event) {
  if ((event as CustomEvent<boolean>).detail === false) signOut();
}
function errorText(e: unknown) {
  if (e instanceof ApiError) {
    if (e.status === 401) { signOut(); return ""; }
    if (e.status === 403) return t("Tu identidad no tiene permiso para ejecutar esta prueba.");
    if (e.status === 503) return t(e.message || "El laboratorio no está disponible. Comprueba su configuración.");
    if (e.message) return t(e.message);
  }
  return t("No se pudo completar la petición al laboratorio.");
}
async function load(refresh = false) {
  loading.value = true;
  historyError.value = "";
  try {
    const session = await loadSession(refresh);
    sessionName.value = session.name || "";
    sessionAgent.value = session.task_agent || "";
    sessionAgentLabel.value = session.task_agent_label || "";
    if (!session.authenticated) { signOut(); return; }
    authenticated.value = true; signedOut.value = false;
    const history = await api.get("/api/laboratorio");
    if (authenticated.value) {
      results.value = history.results;
      inference.value = history.inference || {};
      providerModels.value = history.provider_models || {};
      cibaReady.value = history.ciba === true;
      if (!familyKeys.value.includes(family.value)) choose("autonomo");
    }
  } catch (e) { historyError.value = errorText(e); }
  finally { loading.value = false; }
}
async function run() {
  if (loading.value || running.value || !authenticated.value || loginRequired.value) return;
  const id = selected.value;
  running.value = true;
  delete errors.value[id];
  historyError.value = "";
  notifyActivity();
  try {
    const report = await api.post("/api/laboratorio/" + id);
    if (authenticated.value) results.value[id] = report;
  } catch (e) {
    const partial = e instanceof ApiError ? e.data : null;
    if (!authenticated.value) return;
    if (Array.isArray(partial?.steps)) results.value[id] = partial;
    else delete results.value[id];
    errors.value[id] = errorText(e);
  } finally { running.value = false; notifyActivity(); }
}
onMounted(() => { window.addEventListener("lumen:auth", authChanged); load(); });
onBeforeUnmount(() => window.removeEventListener("lumen:auth", authChanged));
</script>

<template>
  <section class="lab stack">
    <header class="stack">
      <h1 class="display page-title">{{ t('Laboratorio del agente') }}</h1>
      <p class="page-subtitle">{{ t('Explora cómo decide Vault cuando un agente usa su identidad propia o actúa en nombre de la persona de la sesión.') }}</p>
      <div v-if="!loading"><a class="small" href="#agentes-por-tarea">{{ t('Comparar agentes por tarea') }}</a></div>
    </header>
    <p v-if="loading" role="status">{{ t('Cargando el laboratorio…') }}</p>
    <div v-else-if="signedOut" class="card stack">
      <p>{{ t('Entra con Alice o Bob para ejecutar las pruebas y consultar tus resultados.') }}</p>
      <div><a class="btn btn-accent" :href="'/auth/login?volver=laboratorio&amp;caso=' + encodeURIComponent(selected)">{{ t('Entrar con Verify') }}</a></div>
    </div>
    <template v-else>
      <p v-if="historyError" class="notice notice-warn" role="alert">{{ historyError }}
        <button type="button" class="btn btn-sm" @click="load(true)">{{ t('Volver a consultar') }}</button></p>
      <template v-if="authenticated">
        <div class="case-picker">
          <div class="families" role="tablist" :aria-label="t('Familias de pruebas')">
            <button v-for="id in familyKeys" :key="id" :id="'family-' + id" role="tab" type="button"
                    :aria-selected="family === id" :tabindex="family === id ? 0 : -1"
                    aria-controls="family-cases" :disabled="running"
                    @click="family !== id && choose(lastChoice[id])" @keydown="moveFamily">{{ t(families[id].title) }}</button>
          </div>
          <div id="family-cases" role="tabpanel" :aria-labelledby="'family-' + family">
            <div v-if="family !== 'provider'" class="row options" role="group" :aria-label="t('Escenarios de prueba')">
              <button v-for="id in families[family].cases" :key="id" class="btn btn-sm" type="button"
                      :aria-pressed="selected === id" :disabled="running" @click="choose(id)">{{ t(scenarios[id].title) }}</button>
            </div>
          </div>
        </div>
        <component v-if="family === 'llm'" :is="revocationLab" :scenario="selected" :models="inference"
          :previous="result" v-model:running="running" @report="results[selected] = $event"/>
        <component v-else-if="family === 'provider' && Object.keys(providerModels).length" :is="providerLab"
          :models="providerModels" :reports="results" v-model:running="running"
          @report="results[`llm-permisos/${$event.route}`] = $event"/>
        <LabArchitecture v-else :scenario="selected" :person="sessionName" :agent="sessionAgentLabel" :comparison="comparison" :ciba-status="cibaStatus"/>
        <div v-if="!Object.hasOwn(llmCases, selected)" class="scenario-grid">
          <div class="scenario-main stack">
            <CibaApproval v-if="selected === 'ciba'" @status="cibaStatus = $event"/>
            <article v-else class="card stack">
              <h2 class="ui">{{ t(scenario.title) }}</h2>
              <p>{{ t(scenario.goal) }}</p>
              <LabDisclosure v-model="expectedOpen" :title="t('Resultados esperados')">
                <ol class="numbered"><li v-for="step in scenario.expected" :key="step">{{ t(step) }}</li></ol>
                <p v-if="isRarCase(selected)" class="small">{{ t('Si la política humana o el techo deniegan el control, ambas fases reciben 403. Para aislar la restricción RAR, compara una respuesta de control 200 con la respuesta restringida.') }}</p>
              </LabDisclosure>
              <div class="row">
                <a v-if="loginRequired" class="btn btn-accent" :href="'/auth/login?agent=legacy&amp;volver=laboratorio&amp;caso=' + encodeURIComponent(selected)">{{ t('Entrar con el lector del laboratorio') }}</a>
                <button type="button" class="btn" :class="{'btn-accent': !loginRequired}" :disabled="running || loginRequired" @click="run">{{ t('Ejecutar prueba') }}</button>
                <a v-if="result && !running" class="small" href="#resultado-laboratorio" @click="resultOpen = true">{{ t('Ver resultado') }}</a>
                <a class="mobile-permissions small" href="#quien-interviene">{{ t('Quién interviene en Vault') }}</a>
                <span v-if="running" role="status">{{ t('Prueba en curso…') }}</span>
              </div>
            </article>
            <p v-if="errors[selected]" class="notice notice-warn" role="alert">{{ errors[selected] }}</p>
            <LabDisclosure v-if="result && !running" v-model="resultOpen" id="resultado-laboratorio" class="card" :title="t('Última ejecución')">
              <div class="row">
                <span class="pill" :class="{ 'pill-danger': !result.ok }">{{ t(result.ok ? 'Coincide con lo esperado' : 'Resultado inesperado') }}</span></div>
              <div v-if="result.steps.length" class="table-wrap">
                <table class="table"><thead><tr><th scope="col">{{ t('Operación') }}</th><th scope="col">{{ t(selected === 'revocacion-sql' ? 'Esperado' : 'HTTP esperado') }}</th>
                  <th scope="col">{{ t(selected === 'revocacion-sql' ? 'Recibido' : 'HTTP recibido') }}</th><th scope="col">{{ t('Estado') }}</th></tr></thead>
                  <tbody><tr v-for="(step, index) in result.steps" :key="index"><th scope="row">
                    <a v-if="result.trace && step.step_id" :href="'/trazas?id=' + encodeURIComponent(result.trace) + '&llamada=' + encodeURIComponent(step.step_id)">{{ index + 1 }} · {{ t(step.operation) }}</a>
                    <span v-else>{{ index + 1 }} · {{ t(step.operation) }}</span>
                  </th>
                    <td><span v-if="step.protocol === 'mysql'">{{ t(step.expected_label || 'Sin respuesta') }}</span><span v-else class="http-code" :data-http="step.expected">{{ step.expected }}</span></td>
                    <td><span v-if="step.protocol === 'mysql'">{{ t(step.received_label || 'Sin respuesta') }}</span><span v-else class="http-code" :data-http="step.http">{{ step.http || t('Sin respuesta') }}</span></td>
                    <td :class="{ 'pill-danger': !step.ok }">{{ t(step.ok ? 'Coincide' : 'Revisar') }}</td></tr></tbody>
                </table>
              </div>
              <div v-if="result.trace"><a class="btn btn-sm" :href="'/trazas?id=' + encodeURIComponent(result.trace)">{{ t('Abrir traza') }}</a></div>
            </LabDisclosure>
          </div>
          <LabPermissions :scenario="selected" @permissions="readPermissions" @expired="signOut"/>
        </div>
      </template>
    </template>
    <TaskAgentPanel v-if="!loading" :key="sessionName" :previous="results.tareas"/>
  </section>
</template>

<style scoped>
.lab { min-width: 0; }
.case-picker { display: grid; gap: var(--space-3); padding: var(--space-4); background: var(--c-surface); border-radius: var(--radius-md); }
.families { display: flex; flex-wrap: wrap; gap: var(--space-1); width: fit-content; padding: 3px; border-radius: var(--radius-md); background: var(--c-bg); }
.families button { border: 0; padding: var(--space-2) var(--space-3); background: transparent; border-radius: var(--radius-sm); font-weight: var(--type-weight-ui); cursor: pointer; }
.families button[aria-selected="true"] { background: var(--c-text); color: var(--c-bg); }
#resultado-laboratorio { scroll-margin-block-start: var(--space-4); }
.scenario-grid { display:grid; grid-template-columns:minmax(0,2fr) minmax(17rem,1fr); align-items:start; gap:var(--space-4); }
.scenario-main { min-width:0; }
.mobile-permissions { display:none; }
@media(max-width:850px){.scenario-grid{grid-template-columns:minmax(0,1fr)}.mobile-permissions{display:inline}}
.lab h2 { font-size: var(--type-scale-lg); line-height: var(--type-leading-snug); }
.options button[aria-pressed="true"] { color: var(--c-bg); background: var(--c-text); }
.table th { color: var(--c-text-2); }
</style>
