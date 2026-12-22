<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { api, ApiError } from "../../lib/api";
import { t } from "../../lib/i18n";
import { notifyActivity } from "../../lib/session";
import { current, routes } from "../../lib/frontier";
import { revocation } from "../../lib/serieArchitecture";
import ModelMenu from "../chat/ModelMenu.vue";
import ArchitectureDiagram from "../ArchitectureDiagram.vue";
import LabDisclosure from "./LabDisclosure.vue";
import "../../styles/diagram.css";

interface Step {
  step_id: string; operation: string; http: number; offset: number; target: string;
  answer?: string; fingerprint?: string; reason?: string;
}
interface Report { trace: string; route: string; steps: Step[] }
const props = defineProps<{scenario: string; models: Record<string, string>; previous?: Report}>();
const emit = defineEmits<{report: [result: Report]}>();
const running = defineModel<boolean>("running", {required: true});
const chosen = ref(props.previous?.route || current.value.id);
const view = ref<"architecture" | "flow">("architecture");
const error = ref("");
const failedTrace = ref("");
const resultOpen = ref(true);
const route = computed(() => routes.find(r => r.id === chosen.value && props.models[r.id]) || routes.find(r => props.models[r.id])!);
const providers = computed(() => routes.map(r => ({
  id: r.id, label: r.label, hint: r.method, configured: Boolean(props.models[r.id]), selected: r.id === route.value.id,
})));
const revoke = computed(() => props.scenario === "llm-oauth");
const graph = computed(() => revocation(route.value, revoke.value));
const report = computed(() => !running.value && !error.value && props.previous?.route === route.value.id ? props.previous : null);
const title = computed(() => t(revoke.value ? "Revocar el token OAuth" : "Desregistrar el agente"));
watch([chosen, () => props.scenario], () => { error.value = ""; failedTrace.value = ""; resultOpen.value = true; });

async function run() {
  if (running.value) return;
  error.value = ""; failedTrace.value = ""; running.value = true;
  notifyActivity();
  try {
    const data = await api.post("/api/laboratorio/" + props.scenario, {route: route.value.id});
    emit("report", data);
    resultOpen.value = true;
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : t("No se pudo completar la petición al laboratorio.");
    if (e instanceof ApiError) failedTrace.value = e.data?.trace || "";
  } finally { running.value = false; notifyActivity(); }
}
</script>

<template>
  <article class="card stack revocation">
    <div class="row heading">
      <h2 class="ui">{{ title }}</h2>
      <ModelMenu :providers="providers" :model="route.method" :busy="running" @choose="chosen = $event"/>
    </div>
    <p>{{ t(revoke
      ? 'El operador revoca en Vault el JWT de Verify que se usó en el primer turno. Las credenciales del cliente de Verify siguen activas.'
      : 'El operador retira temporalmente del registro al agente de esta ruta. Conserva su entidad y sus políticas y restaura el registro al terminar.') }}</p>
    <div class="checks">
      <section>
        <span class="label">01 · Vault</span>
        <strong>{{ t('¿Puede emitir otra credencial?') }}</strong>
        <p class="small">{{ t('Lumen repite la petición a Vault con el mismo JWT y el mismo RAR.') }}</p>
      </section>
      <section>
        <span class="label">02 · {{ route.label }}</span>
        <strong>{{ t('¿Puede seguir hablando con el modelo?') }}</strong>
        <p class="small">{{ t('El segundo turno pregunta qué tarifa eligió. Usa la credencial del primer turno, incluso si Vault deniega la nueva emisión.') }}</p>
      </section>
    </div>
    <div class="row">
      <button type="button" class="btn btn-accent" :disabled="running" @click="run">{{ t(running ? 'Prueba en curso…' : 'Ejecutar prueba') }}</button>
      <span class="small muted" role="status">{{ props.models[route.id] }} · {{ t('Dos turnos reales, sin usar la caché del chat.') }}</span>
    </div>
    <p v-if="revoke && route.id === 'xai-dynamic'" class="small muted">{{ t('Si xAI aún acepta la clave, Lumen repite el segundo turno una vez tras esperar seis segundos.') }}</p>
    <p v-if="error" class="notice notice-warn" role="alert">{{ error }}
      <a v-if="failedTrace" :href="'/trazas?id=' + failedTrace">{{ t('Abrir traza') }}</a>
    </p>
  </article>
  <LabDisclosure v-if="report" v-model="resultOpen" class="card" :title="t('Última ejecución')" :detail="route.label + ' · ' + route.method">
    <div class="rows" aria-live="polite">
      <a v-for="step in report.steps" :key="step.step_id" class="step" :href="'/trazas?id=' + report.trace + '&llamada=' + step.step_id">
        <time>+{{ (step.offset / 1000).toFixed(2) }} s</time>
        <div>
          <strong>{{ step.target === 'vault' ? 'Vault' : route.label }} · {{ step.operation }}</strong>
          <p v-if="step.answer">{{ step.answer }}</p>
          <p v-if="step.reason === 'invalid_api_key'">{{ t('El LLM Provider ha rechazado la clave de API.') }}</p>
          <p v-if="step.reason === 'registration_required'">{{ t('Vault exige que la entidad esté registrada como agente.') }}</p>
          <code v-if="step.fingerprint">SHA-256 · {{ step.fingerprint }}…</code>
        </div>
        <span class="http-code" :class="{rejected:step.http >= 400}" :data-http="step.http">HTTP {{ step.http }} ↗</span>
      </a>
    </div>
    <p class="small">{{ t('Compara las huellas de ambos turnos. La huella de la petición a Vault corresponde al JWT de Verify.') }}</p>
    <div><a class="btn btn-sm" :href="'/trazas?id=' + report.trace">{{ t('Abrir traza') }} →</a></div>
  </LabDisclosure>
  <LabDisclosure class="card lab-visual" :title="t('Recorrido previsto')" :detail="route.label + ' · ' + route.method">
    <ArchitectureDiagram v-model:view="view" :graph="graph" :scenario="scenario + route.id" :title="title"
      :caption="t('El diagrama muestra las llamadas previstas. Abre la traza para comprobar los códigos HTTP y los mensajes de cada turno.')"/>
  </LabDisclosure>
</template>

<style scoped>
.revocation,.lab-visual { min-width:0; }
.heading { justify-content:space-between; }
.heading h2 { font-size:var(--type-scale-lg); }
.heading :deep(.menu) { top:calc(100% + var(--space-2)); bottom:auto; }
.checks { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:var(--space-3); }
.checks section { display:grid; align-content:start; gap:var(--space-2); padding:var(--space-4); background:var(--c-bg); border-radius:var(--radius-md); }
.step { display:grid; grid-template-columns:6rem minmax(0,1fr) auto; gap:var(--space-3); align-items:center; padding:var(--space-3); border-bottom:1px solid var(--c-border); text-decoration:none; }
.step:hover,.step:focus-visible { background:var(--c-bg); border-radius:var(--radius-sm); }
.step time,.step code { color:var(--c-text-2); font:var(--type-scale-sm) var(--font-mono,monospace); overflow-wrap:anywhere; }
.step p { margin-block:var(--space-1); }
.step code { display:block; margin-top:var(--space-1); }
.step .rejected { color:var(--color-http-forbidden); }
.lab-visual :deep(.map) { width:100%; min-width:0; }
@media(max-width:640px) {
  .checks { grid-template-columns:1fr; }
  .step { grid-template-columns:minmax(0,1fr) auto; padding-inline:0; }
  .step time { grid-column:1/-1; }
  .heading :deep(.menu) { left:0; right:auto; }
}
</style>
