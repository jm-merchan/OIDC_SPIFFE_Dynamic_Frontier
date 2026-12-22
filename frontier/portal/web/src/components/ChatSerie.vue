<script setup lang="ts">
import { t, pageLang } from "../lib/i18n";
import ModelMenu from "./chat/ModelMenu.vue";
import {routes, current, choose, configure} from "../lib/frontier";
import {computed, onMounted, ref} from "vue";
import {api, ApiError} from "../lib/api";
import {loadSession, notifyActivity} from "../lib/session";
import ChatMessages from "./chat/ChatMessages.vue";
import ChatComposer from "./chat/ChatComposer.vue";
import type {ChatMessage} from "./chat/types";

const signed = ref(false), listo = ref(false), busy = ref(false), aviso = ref("");
const mensajes = ref<ChatMessage[]>([]), propuesta = ref("");
const eligiendo = ref(false), planes = ref<{id: number; name: string}[]>([]);
const models = ref<Record<string,string>>({});
const tracing = ref(false);
const providers = computed(() => routes.map(r => ({
  id: r.id, label: r.label + " · " + r.method.split(" · ")[0], selected: Boolean(models.value[r.id]) && r.id === current.value.id,
  configured: Boolean(models.value[r.id]), hint: models.value[r.id] || t("No configurado")
})));
function mostrar(r: any) {
  tracing.value = r.tracing === true;
  models.value = r.models || {};
  configure(models.value);
  mensajes.value = r.messages; propuesta.value = r.pending?.tarifa || ""; }
async function elegirTarifa() {
  if (eligiendo.value) { eligiendo.value = false; return; }
  busy.value = true; aviso.value = ""; notifyActivity();
  try {
    planes.value = (await api.get("/api/applications/plans")).plans;
    eligiendo.value = true;
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) signed.value = false;
    aviso.value = e instanceof ApiError && e.message ? e.message : t("No se pudo consultar el catálogo.");
  } finally { busy.value = false; notifyActivity(); }
}
onMounted(async () => {
  try { signed.value = (await loadSession()).authenticated; if(signed.value) mostrar(await api.get("/api/chat")); }
  catch { aviso.value = t("No se pudo recuperar la sesión."); } finally { listo.value = true; }
});
async function enviar(text: string) {
  if (busy.value) return;
  if (!models.value[current.value.id]) { aviso.value = t("No configurado"); return; }
  busy.value = true; eligiendo.value = false; aviso.value = ""; notifyActivity();
  try { mostrar(await api.post("/api/chat/message", {text, route: current.value.id})); }
  catch(e) { if(e instanceof ApiError && e.status===401) { signed.value=false; mensajes.value=[]; propuesta.value=""; }
    aviso.value = e instanceof ApiError && e.message ? e.message : t("No se pudo completar la consulta. Inténtalo de nuevo."); }
  finally { busy.value = false; notifyActivity(); }
}
</script>
<template>
  <section class="conversation">
    <span class="label eyebrow"><span class="dot" aria-hidden="true"></span>{{ t('Demostración · datos ficticios') }}</span>
    <div class="welcome"><div class="orb" aria-hidden="true"></div>
      <div class="headline"><h1 v-if="pageLang() === 'en'"><em>Energy</em> assistant</h1><h1 v-else>Asistente de <em>energía</em></h1></div>
      <p class="muted lead">{{ t('Compara las tarifas de Lumen y prepara una solicitud. Tu identidad en Verify determina qué puedes hacer con ella.') }}</p>
    </div>
    <ChatMessages :messages="mensajes"/>
    <p v-if="aviso" class="notice notice-warn" role="alert">{{aviso}}</p>
    <div v-if="propuesta" class="card stack pending"><strong>{{propuesta}}</strong><span>{{ t('Pendiente de confirmación en el formulario.') }}</span><a class="btn btn-accent" href="/solicitud">{{ t('Continuar solicitud') }}</a></div>
    <template v-if="signed">
      <div class="row opciones"><button class="btn btn-sm" :disabled="busy" @click="enviar(t('¿Qué tarifas ficticias ofrece Lumen?'))">{{ t('Consultar tarifas') }}</button><button class="btn btn-sm" :disabled="busy" :aria-expanded="eligiendo" @click="elegirTarifa">{{ t('Preparar solicitud') }}</button></div>
      <div v-if="eligiendo" class="card stack pending" role="group" :aria-label="t('Elegir tarifa')">
        <strong>{{ t(planes.length ? "¿Qué tarifa quieres solicitar?" : "El catálogo de Lumen está vacío.") }}</strong>
        <div class="row opciones"><button v-for="plan in planes" :key="plan.id" type="button" class="btn btn-sm" :disabled="busy" @click="enviar(t('Quiero preparar una solicitud de {plan}.', {plan: plan.name}))">{{ plan.name }}</button></div>
      </div>
      <p v-if="busy" role="status" class="small muted">{{ t('Lumen está preparando tu respuesta…') }}</p>
      <p v-if="tracing" class="small muted tracing-note">{{ t('LangSmith recibe tu pregunta y la respuesta de Lumen para evaluar el chat. Usa solo datos ficticios.') }}</p>
      <ChatComposer :busy="busy" @send="enviar"><ModelMenu :providers="providers" :model="models[current.id] || t('No configurado')" :busy="busy" @choose="choose"/></ChatComposer>
    </template>
    <div v-else-if="listo" class="card-flat stack acceso"><strong>{{ t('Accede a tu espacio') }}</strong><p class="muted">{{ t('Entra como Alice o Bob para consultar el catálogo y las solicitudes del laboratorio.') }}</p><div><a class="btn btn-accent" href="/auth/login">{{ t('Entrar con Verify') }}</a></div></div>
  </section>
</template>

<style scoped>
.acceso{padding:var(--space-6);max-width:38rem}.opciones{flex-wrap:wrap}.welcome{margin-bottom:var(--space-4)}

.conversation { display: flex; flex-direction: column; gap: var(--space-4); min-width: 0; max-width: 51rem; width: 100%; margin-inline: auto; }
.eyebrow { display: inline-flex; align-items: center; gap: var(--space-2); }
.dot { width: 0.5rem; height: 0.5rem; border-radius: 50%; background: var(--color-accent-strong); }
.welcome { display: flex; flex-direction: column; gap: var(--space-4); padding-block: var(--space-8) var(--space-2); }
.orb { width: 3rem; height: 3rem; border-radius: 50%; background: var(--color-accent); }
.headline :deep(h1) {
  font-size: var(--type-scale-3xl); line-height: var(--type-leading-tight); letter-spacing: var(--type-tracking-tight);
  font-weight: var(--type-weight-display); font-variation-settings: "ROND" var(--roundness-display);
}
.headline :deep(em) { font-style: normal; color: var(--color-accent-strong); }
.lead { max-width: 31rem; }
.pending { padding: var(--space-4); gap: var(--space-2); border-color: var(--color-accent-strong); }
.loading { animation: pulse 1.6s ease-in-out infinite; }
.fineprint { text-align: center; }
@keyframes pulse { 50% { opacity: 0.45; } }
@media (max-width: 850px) {
  .welcome { padding-top: var(--space-4); }
  .headline :deep(h1) { font-size: var(--type-scale-2xl); }
}
@media (prefers-reduced-motion: reduce) { .loading { animation: none; } }
</style>
