<script setup lang="ts">
// Floating live call flow of the session's current execution, on every page. It polls GET /api/live-flow: quickly
// while an operation runs, slowly when idle, at once when a page announces activity, and not at all in a hidden tab.
import { onBeforeUnmount, onMounted, ref } from "vue";
import { api, ApiError } from "../lib/api";
import { t, pageLang, locale } from "../lib/i18n";
import LiveCallFlowPanel from "./LiveCallFlowPanel.vue";
import { withLabActors } from "./trace/types";

const messages = {
  title: t("Flujo de llamadas"), eyebrow: t("Esta ejecución"), expand: t("Abrir flujo de llamadas"),
  collapse: t("Contraer flujo de llamadas"), running: t("En curso"), done: t("Finalizada"),
  failed: t("Finalizada con errores"), waiting: t("Esperando llamadas"), empty: t("Las llamadas aparecerán al iniciar una operación."),
  login: t("Entrar con Verify"), anonymous: t("Entra con Verify para ver el flujo de tu sesión."),
  hop: t("salto"), hops: t("saltos"), trace: t("Abrir traza"), pending: t("En curso…"),
  noResponse: t("Sin respuesta registrada"), finished: t("Completada"), error: t("Error"),
  scroll: t("Diagrama de llamadas de esta ejecución"), resize: t("Cambiar el tamaño del panel"),
  layerNames: { human: t("Persona"), ceiling: t("Techo"), agent: t("Agente"), rar: t("RAR") },
  layerStates: { applied: t("Interviene"), unused: t("No interviene"), unknown: t("Sin determinar") },
};
const empty = { traceId: "", authenticated: false, busy: false, failed: false, actors: [], calls: [] };
const snapshot = ref<any>(empty);
let timer: ReturnType<typeof setTimeout> | undefined;
let stopped = false;
let generation = 0;
let fastUntil = 0;

async function poll() {
  clearTimeout(timer);
  if (stopped) return;
  const request = ++generation;
  if (!document.hidden) {
    try {
      const next = withLabActors(await api.get("/api/live-flow"));
      if (request !== generation || stopped) return;
      if (JSON.stringify(next) !== JSON.stringify(snapshot.value)) snapshot.value = next;
    } catch (error) {
      if (request === generation && error instanceof ApiError && error.status === 401) snapshot.value = empty;
    }
  }
  if (!stopped && request === generation) timer = setTimeout(poll, snapshot.value.busy || Date.now() < fastUntil ? 450 : 2500);
}
function now() {
  fastUntil = Date.now() + 3000;
  poll();
}

onMounted(() => {
  window.addEventListener("lumen:activity", now);
  document.addEventListener("visibilitychange", now);
  poll();
});
onBeforeUnmount(() => {
  stopped = true;
  clearTimeout(timer);
  window.removeEventListener("lumen:activity", now);
  document.removeEventListener("visibilitychange", now);
});
</script>

<template>
  <LiveCallFlowPanel :snapshot="snapshot" :messages="messages" :locale="locale(pageLang())" panel-id="lcf-panel" />
</template>
