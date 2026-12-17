<script setup lang="ts">
// La matriz reproduce los dos ejes del panel original. La selección de una celda solo cambia la vista previa.
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from "vue";
import { api, ApiError } from "../../lib/api";
import { notifyActivity } from "../../lib/session";
import { t } from "../../lib/i18n";
import LabDisclosure from "./LabDisclosure.vue";
import ChoiceMenu from "../ChoiceMenu.vue";

interface Decision { operation: string; label: string; expected: boolean; detail: string; reason: string }
interface Cell { mode: string; summary: string; compare_label: string; preview_title: string; decisions: Decision[] }
interface Profile { key: string; label: string; cells: Cell[] }
interface View {
  ready: boolean; authenticated: boolean; busy: boolean; title: string; active: string; matrix_active: string | null;
  current: { profile: string; name: string; title: string; summary: string } | null;
  agents: { mode: string; label: string; name?: string }[]; profiles: Profile[]; choices: { mode: string; label: string }[];
}

interface Report {ok: boolean; trace: string; steps: {operation:string; http:number|null; expected:number; ok:boolean; step_id?:string}[]}
const props = defineProps<{previous?: Report}>();
const view = ref<View | null>(null);
const panel = ref<HTMLElement | null>(null);
const expanded = ref(true);
const selected = ref({profile: "alice", mode:"legacy"});
const agent = ref("legacy");
const warning = ref("");
const running = ref(false);
const report = ref<Report | null>(props.previous ?? null);
const isCurrent = (profile:string, mode:string) => view.value?.current?.profile === profile && view.value.matrix_active === mode;
const isSelected = (profile:string, mode:string) => selected.value.profile === profile && selected.value.mode === mode;
const preview = computed(() => view.value?.profiles.find(p => p.key === selected.value.profile)?.cells.find(c => c.mode === selected.value.mode));
function choose(profile:string, mode:string) {
  selected.value = {profile,mode};
  if (view.value?.choices.some(c => c.mode === mode)) agent.value = mode;
}
async function load() {
  warning.value = "";
  try {
    const data: View = await api.get("/api/task-agents");
    view.value = data;
    choose(data.current?.profile || "alice", data.active);
  } catch { warning.value = t("No se pudo cargar la matriz de permisos."); }
}
async function testActive() {
  if (running.value || !view.value?.authenticated) return;
  running.value = true; report.value = null; warning.value = ""; notifyActivity();
  try { report.value = await api.post("/api/laboratorio/tareas"); }
  catch(e) {
    if (e instanceof ApiError && e.data?.steps) report.value = e.data;
    warning.value = t(e instanceof ApiError ? e.message : "No se pudo completar la petición al laboratorio.");
  } finally { running.value = false; notifyActivity(); }
}
async function showPanel() {
  if (location.hash !== "#agentes-por-tarea") return;
  expanded.value = true;
  await nextTick();
  panel.value?.querySelector("summary")?.focus({preventScroll: true});
  panel.value?.scrollIntoView({block: "start"});
}
function sameAnchor(event: MouseEvent) {
  const link = event.target instanceof Element && event.target.closest("a");
  if (link && link.hash === "#agentes-por-tarea" && link.href === location.href) {
    event.preventDefault();
    showPanel();
  }
}
onMounted(() => {
  window.addEventListener("hashchange", showPanel);
  document.addEventListener("click", sameAnchor);
  showPanel();
  load();
});
onBeforeUnmount(() => {
  window.removeEventListener("hashchange", showPanel);
  document.removeEventListener("click", sameAnchor);
});
</script>

<template>
  <section id="agentes-por-tarea" ref="panel" class="agents card">
    <LabDisclosure v-model="expanded" :title="t('Agentes por tarea')" :detail="view?.current?.title">
      <p v-if="warning" class="notice notice-warn" role="alert">{{ warning }}
        <button v-if="!view" type="button" class="btn btn-sm" @click="load">{{ t('Volver a consultar') }}</button></p>
      <p v-if="!view && !warning" role="status">{{ t('Consultando las políticas…') }}</p>
      <template v-if="view">
        <p>{{ t('Selecciona una combinación para comparar los permisos previstos de Alice y Bob con el techo de cada agente.') }}</p>
          <div class="table-wrap" tabindex="0" role="region" :aria-label="t('Comparación de permisos por usuario y agente')">
            <table class="table matrix">
              <caption class="sr-only">{{ t('Permisos esperados según el usuario y el agente elegido') }}</caption>
              <thead>
                <tr class="axis">
                  <td></td>
                  <th scope="colgroup" :colspan="view.agents.length">{{ t('Agente · techo de la delegación') }}</th>
                </tr>
                <tr>
                  <th scope="col">{{ t('Usuario autenticado') }}</th>
                  <th v-for="column in view.agents" :key="column.mode" scope="col" :class="{ current: column.mode === view.matrix_active }">
                    <code v-if="column.name" class="agent-name">{{ column.name }}</code>
                    {{ column.label }}
                    <span v-if="column.mode === view.matrix_active" class="marker">{{ t('Agente activo') }}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="profile in view.profiles" :key="profile.key" :class="{ current: view.current?.profile === profile.key }">
                  <th scope="row">
                    {{ profile.label }}
                    <small class="profile-role">{{ profile.key === 'alice' ? t('Escritora') : t('Supervisor') }}</small>
                    <span v-if="view.current?.profile === profile.key" class="marker">{{ t('Tu perfil') }}</span>
                  </th>
                  <td v-for="cell in profile.cells" :key="cell.mode">
                    <button type="button" class="cell" :class="{ mine: isCurrent(profile.key, cell.mode), chosen: isSelected(profile.key, cell.mode) }"
                            :aria-label="cell.compare_label + ': ' + cell.summary" :aria-pressed="isSelected(profile.key, cell.mode)"
                            :aria-current="isCurrent(profile.key, cell.mode) ? 'true' : undefined" @click="choose(profile.key, cell.mode)">
                      <span v-if="isCurrent(profile.key, cell.mode)" class="marker">{{ t('Tu sesión') }}</span>
                      <span v-for="decision in cell.decisions" :key="decision.operation" class="op" :class="{ no: !decision.expected }">
                        <span class="tick" aria-hidden="true">{{ decision.expected ? '✓' : '' }}</span>{{ decision.label }}
                      </span>
                    </button>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <p class="small muted key">
            <span class="op"><span class="tick" aria-hidden="true">✓</span>{{ t('Permitido') }}</span>
            <span class="op no"><span class="tick" aria-hidden="true"></span>{{ t('No permitido') }}</span>
          </p>

          <div v-if="preview" class="card-flat stack" aria-live="polite" aria-atomic="true">
            <div class="row spread">
              <strong class="ui small">{{ isCurrent(selected.profile, selected.mode) ? t('Tu combinación') : preview.preview_title }}</strong>
              <button v-if="view.current && !isCurrent(selected.profile, selected.mode)" class="btn btn-ghost btn-sm" type="button"
                      @click="choose(view.current.profile, view.matrix_active!)">{{ t('Volver a mi combinación') }}</button>
            </div>
            <div class="decisions">
              <div v-for="decision in preview.decisions" :key="decision.operation" class="stack tight">
                <strong class="ui small">{{ decision.label }}</strong>
                <span class="small">{{ decision.detail }}</span>
                <span class="small" :class="decision.expected ? 'allowed' : 'limited'"><span aria-hidden="true">{{ decision.expected ? '✓' : '⊘' }}</span> {{ decision.reason }}</span>
              </div>
            </div>
          </div>

        <section class="task-actions stack">
          <div v-if="view.authenticated" class="row">
            <button type="button" class="btn btn-sm" :disabled="running || view.busy" @click="testActive">{{ t('Comprobar en Vault') }}</button>
            <span class="small">{{ view.current?.title }} · {{ t('Sesión activa') }}</span>
          </div>
          <p v-if="running" role="status">{{ t('Prueba en curso…') }}</p>
          <div v-if="report" class="stack" aria-live="polite">
            <h3 class="ui">{{ t('Última ejecución') }}</h3>
            <ul class="checks"><li v-for="(step, i) in report.steps" :key="i">
              <a v-if="report.trace && step.step_id" :href="'/trazas?id=' + encodeURIComponent(report.trace) + '&llamada=' + encodeURIComponent(step.step_id)">{{ step.operation }}</a>
              <span v-else>{{ step.operation }}</span> · {{ t('HTTP esperado') }} {{ step.expected }} · {{ t('HTTP recibido') }} {{ step.http ?? t('Sin respuesta') }}
            </li></ul>
            <a v-if="report.trace" :href="'/trazas?id=' + encodeURIComponent(report.trace)">{{ t('Abrir traza') }}</a>
          </div>
          <ChoiceMenu class="task-choice" :label="t('Agente de la próxima sesión')" :model-value="agent"
                      :options="view.choices.map(choice => ({id: choice.mode, label: choice.label}))"
                      @update:model-value="choose(view.current?.profile || selected.profile, $event)"/>
          <p v-if="!view.ready" class="small">{{ t('El cuaderno 09 habilita los tres agentes por tarea. La sesión estándar está disponible.') }}</p>
          <p v-else class="small">{{ t('Verify abrirá una nueva sesión con el agente seleccionado.') }}</p>
          <div><a v-if="!running && !view.busy && (!view.authenticated || agent !== view.active)" class="btn btn-accent" :href="'/auth/login?agent=' + encodeURIComponent(agent) + '&volver=tareas'">{{ view.authenticated ? t('Activar y entrar con Verify') : t('Entrar con Verify') }}</a></div>
        </section>
      </template>
    </LabDisclosure>
  </section>
</template>

<style scoped>
.agents { min-width:0; scroll-margin-block-start:var(--space-4); }
.task-actions {border-top:1px solid var(--c-border);padding-top:var(--space-3)}
.task-choice {max-width:24rem}
.checks {padding-inline-start:1.2rem}
.matrix {border-collapse:separate; border-spacing:0;}
/* One orange rule between agent modes: each column is a different agent, so a different ceiling. */
.matrix tr > :nth-child(n + 3) { border-left: 2px solid var(--color-accent); }
.matrix tbody td { padding: var(--space-1) var(--space-2); }
.agent-name { display: block; font-size: var(--type-scale-xs); font-weight: var(--type-weight-text); color: var(--c-text-2); overflow-wrap: anywhere; }
.matrix th, .matrix td { vertical-align: top; border: 0; padding: 0; }
.matrix td { height: 1px; }
/* Equal columns and top-aligned headings: the agent names sit on one line whatever the label under them wraps to. */
.matrix { table-layout: fixed; min-width: 38rem; }
.matrix tr > :first-child { width: 6.5rem; }
.matrix thead th { padding: var(--space-2); color: var(--c-text); vertical-align: top; }
.matrix tbody th { padding: var(--space-3) var(--space-2); color: var(--c-text); white-space: nowrap; }
.profile-role { display: block; color: var(--c-text-2); font-weight: var(--type-weight-text); }
.matrix .axis th {
  font-family: var(--font-mono), ui-monospace, monospace; font-size: var(--type-scale-xs); font-weight: var(--type-weight-text);
  letter-spacing: var(--type-tracking-label); text-transform: uppercase; color: var(--c-text-2); line-height: var(--type-leading-snug);
}
.matrix thead tr:last-child th:first-child { color: var(--c-text-2); font-weight: var(--type-weight-text); }
.marker {
  display: block; width: fit-content; margin-top: var(--space-1); padding: 0 var(--space-2); border-radius: var(--radius-pill);
  font-size: var(--type-scale-xs); font-weight: var(--type-weight-text); line-height: var(--type-leading-body); white-space: nowrap;
  background: color-mix(in srgb, var(--color-accent) 16%, var(--c-surface)); color: var(--c-text);
}
.cell {
  display: flex; flex-direction: column; gap: var(--space-1); width: 100%; height: 100%; padding: var(--space-3); text-align: left; cursor: pointer;
  font-size: var(--type-scale-xs); line-height: var(--type-leading-snug);
  border: 1.5px solid transparent; border-radius: var(--radius-sm); background: var(--c-surface);
  transition: border-color var(--motion-fast) var(--motion-ease);
}
.cell:hover { border-color: var(--c-border); }
.cell.chosen { border-color: var(--c-text); }
.cell.mine { border-color: var(--color-accent-strong); }
.cell .marker { margin: 0 0 var(--space-1); background: var(--color-accent); color: #1e1b1a; }
.op { display: flex; align-items: center; gap: var(--space-2); color: var(--c-text); }
.op.no { color: var(--c-text-2); }
.tick {
  display: grid; place-items: center; flex: none; width: 1rem; height: 1rem; border-radius: 50%; font-size: 0.625rem; line-height: 1;
  background: var(--c-text); color: var(--c-bg);
}
.op.no .tick { background: transparent; box-shadow: inset 0 0 0 1.5px var(--c-border); }
.key { display: flex; gap: var(--space-4); flex-wrap: wrap; }
.key .op { color: inherit; }
.decisions { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: var(--space-3); }
.allowed { color: var(--color-ok); font-weight: var(--type-weight-ui); }
.limited { color: var(--color-danger); }
.sr-only { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
@media (max-width: 600px) {
  .decisions { grid-template-columns: minmax(0, 1fr); }
}
</style>
