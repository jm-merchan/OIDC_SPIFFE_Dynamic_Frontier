<script setup lang="ts">
import { t, locale, pageLang } from "../../lib/i18n";
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { api, ApiError } from "../../lib/api";
import ServiceIcon from "../ServiceIcon.vue";

import TraceFlow from "./TraceFlow.vue";
import { destinations, duration, callStatus, withLabActors, type Trace, type TraceSummary } from "./types";

const traceId = new URLSearchParams(location.search).get("id");
const traces = ref<TraceSummary[]>([]);
const trace = ref<Trace | null>(null);
const ready = ref(false);
const signIn = ref(false);
const error = ref("");
const loading = ref(false);
const request = new AbortController();
let refreshTimer: number | undefined;

const date = new Intl.DateTimeFormat(locale(pageLang()), { dateStyle: "short", timeStyle: "medium" });
const services = computed(() => trace.value ? destinations(trace.value) : []);
const denegadas = computed(() => trace.value?.calls.filter(call => call.http_status === 403).length || 0);
function outcome(item: TraceSummary) {
  if (item.busy) return t("En curso");
  return t(item.failed ? "Con error" : "Completada");
}
async function load() {
  if (loading.value) return;
  window.clearTimeout(refreshTimer);
  error.value = "";
  loading.value = true;
  try {
    if (traceId !== null) {
      if (!/^[0-9a-f]{32}$/.test(traceId)) {
        error.value = t("El identificador de esta traza es incorrecto.");
        return;
      }
      trace.value = withLabActors(await api.get("/api/traces/" + traceId, request.signal) as Trace);
    } else {
      const history = await api.get("/api/traces", request.signal);
      traces.value = history.traces;
    }
    if (trace.value?.busy || trace.value?.langsmith?.status === "pending" || traces.value.some(item => item.busy || item.langsmith?.status === "pending")) {
      refreshTimer = window.setTimeout(load, 1500);
    }
  } catch (e) {
    if (request.signal.aborted) return;
    signIn.value = e instanceof ApiError && e.status === 401;
    error.value = t(e instanceof ApiError && e.status === 404
      ? "La traza no está disponible en esta sesión."
      : "No se han podido cargar las trazas.");
    trace.value = null;
    traces.value = [];
  } finally { ready.value = true; loading.value = false; }
}
onMounted(load);
onBeforeUnmount(() => { request.abort(); window.clearTimeout(refreshTimer); });
</script>

<template>
  <section class="stack trace-page">
    <header v-if="!trace" class="stack">
      <h1 class="display page-title">{{ t('Trazas') }}</h1>
      <p v-if="signIn" class="page-subtitle">{{ t('Entra con Verify para consultar las ejecuciones de tu sesión.') }}</p>
    </header>
    <p v-if="!ready" role="status">{{ t('Cargando las trazas…') }}</p>
    <div v-else-if="signIn"><a class="btn btn-accent" href="/auth/login">{{ t('Entrar con Verify') }}</a></div>
    <div v-else-if="error" class="stack">
      <p class="notice notice-warn" role="alert">{{ error }}</p>
      <div class="row"><a v-if="traceId !== null" class="btn" href="/trazas">{{ t('Ver historial') }}</a>
        <button class="btn" @click="load">{{ t('Volver a intentar') }}</button></div>
    </div>
    <template v-else-if="trace">
      <div class="row spread">
        <a href="/trazas">{{ t('Volver al historial') }}</a>
        <a v-if="trace.langsmith?.status === 'sent'" class="btn btn-ink btn-sm" :href="trace.langsmith.url"
           target="_blank" rel="noopener noreferrer"><ServiceIcon service="langsmith" />{{ t('Abrir en LangSmith') }} ↗</a>
        <span v-else-if="trace.langsmith" class="small" role="status">{{ t(trace.langsmith.status === 'pending'
          ? 'Enviando a LangSmith…' : 'LangSmith no disponible · traza local') }}</span>
      </div>
      <header class="trace-head">
        <p class="label">{{ t('Traza de ejecución') }} · {{ date.format(trace.started_ms) }}</p>
        <div class="row spread"><h1 class="display page-title">{{ t(trace.operation) }}</h1>
          <span class="pill" :class="{ 'pill-danger': trace.failed }">{{ !trace.busy && denegadas ? t(denegadas === 1 ? '1 llamada denegada' : '{count} llamadas denegadas', {count: denegadas}) : outcome(trace) }}</span></div>
        <dl class="card facts">
          <div><dt>{{ t('Duración') }}</dt><dd>{{ duration(trace.duration_ms) }}</dd></div>
          <div><dt>{{ t('Llamadas') }}</dt><dd>{{ trace.count }}</dd></div>
          <div v-if="services.length"><dt>{{ t('Servicios') }}</dt><dd class="services">
            <span v-for="actor in services" :key="actor.id"><ServiceIcon :service="actor.id" :size="18"/>{{ actor.name }}</span>
          </dd></div>
        </dl>
        <p class="small">{{ t('Trace ID ·') }} <code class="break">{{ trace.traceId }}</code></p>
      </header>
      <div v-if="trace.calls.some(c => c.step_kind === 'Inferencia')" class="identities">
        <div v-for="c in trace.calls.filter(c => c.step_kind === 'Inferencia')" :key="c.id" class="card">
          <span class="label">{{ c.phase === 'classifier' ? t('Clasificador') : 'Deep Agent' }}</span>
          <strong>{{ c.agent_name }}</strong>
          <span class="small">{{ c.model }} · {{ t('Huella') }} <code>{{ c.token_hash }}</code></span>
          <span v-if="c.issued_trace" class="small">{{ t('Credencial reutilizada, emitida en la traza') }} <code class="break">{{ c.issued_trace }}</code></span>
          <code v-if="c.provider_request_id">{{ c.provider_request_id }}</code>
        </div>
      </div>
      <TraceFlow :trace="trace"/>
      <details class="card">
        <summary>{{ t('Tabla técnica de llamadas') }}</summary>
        <div class="table-wrap">
          <table class="table"><thead><tr><th>{{ t('Paso') }}</th><th>{{ t('Origen') }}</th><th>{{ t('Destino') }}</th><th>{{ t('Inicio') }}</th><th>{{ t('Duración') }}</th><th>{{ t('Estado') }}</th></tr></thead>
            <tbody><tr v-for="(call,index) in trace.calls" :key="call.id">
              <th scope="row">{{ index + 1 }} · {{ t(call.title) }}</th><td>{{ trace.actors.find(a => a.id === call.source)?.name || call.source }}</td><td>{{ trace.actors.find(a => a.id === call.target)?.name || call.target }}</td>
              <td>{{ duration(call.offset_ms) }}</td><td>{{ duration(call.duration_ms) }}</td><td><span class="http-code" :data-http="call.http_status">{{ callStatus(call) }}</span></td>
            </tr></tbody>
          </table>
        </div>
      </details>
    </template>
    <template v-else>
      <div class="row spread"><h2 class="ui">{{ t('Historial de esta sesión') }}</h2>
        <button class="btn btn-sm" :disabled="loading" @click="load">{{ t('Actualizar') }}</button></div>
      <div v-if="!traces.length" class="card stack"><p>{{ t('Todavía no hay operaciones registradas en esta sesión.') }}</p>
        <div><a class="btn" href="/">{{ t('Ir al asistente') }}</a></div></div>
      <div v-else class="card table-wrap">
        <table class="table history"><thead><tr><th scope="col">{{ t('Operación') }}</th><th scope="col">{{ t('Inicio') }}</th>
          <th scope="col">{{ t('Duración') }}</th><th scope="col">{{ t('Estado') }}</th></tr></thead>
          <tbody><tr v-for="item in traces" :key="item.traceId">
            <th scope="row"><div class="history-operation"><div><a :href="'/trazas?id=' + item.traceId">{{ t(item.operation) }}</a>
              <small>{{ item.count }} {{ t(item.count === 1 ? 'llamada' : 'llamadas') }}</small></div>
              <a v-if="item.langsmith?.status === 'sent'" class="btn btn-sm" :href="item.langsmith.url"
                 target="_blank" rel="noopener noreferrer" :aria-label="t('Abrir en LangSmith')">LangSmith ↗</a>
              </div></th>
            <td>{{ date.format(item.started_ms) }}</td><td>{{ duration(item.duration_ms) }}</td>
            <td><span :class="{ 'pill-danger': item.failed }">{{ outcome(item) }}</span></td>
          </tr></tbody>
        </table>
      </div>
    </template>
  </section>
</template>

<style scoped>
.identities {display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:var(--space-3)}
.identities .card {display:grid;gap:var(--space-2);overflow-wrap:anywhere;min-width:0}
.identities code {font-size:.76rem}
.trace-page { min-width: 0; }
.trace-page h2 { font-size: var(--type-scale-lg); line-height: var(--type-leading-snug); }
.trace-head { display: flex; flex-direction: column; gap: var(--space-3); }
.facts { display: flex; flex-wrap: wrap; padding: 0; }
.facts > div { padding: var(--space-3) var(--space-4); border-right: 1px solid var(--c-border); }
.facts > div:last-child { flex: 1; border: 0; }
.facts dt { font-size: var(--type-scale-xs); color: var(--c-text-2); }
.facts dd { font-weight: var(--type-weight-ui); }
.services, .services span { display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap; }
.services { gap: var(--space-2) var(--space-4); }
.history th[scope="row"] { color: var(--c-text); font-size: var(--type-scale-sm); }
.history-operation { display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap: .75rem 2rem; padding-right:1rem; }
.history-operation small { margin-top:.3rem; }
.history small { display: block; color: var(--c-text-2); font-weight: var(--type-weight-text); }
.trace-page details .table-wrap { margin-top: var(--space-4); }
@media (max-width: 600px) { .table-wrap { padding: var(--space-2); } }
</style>
