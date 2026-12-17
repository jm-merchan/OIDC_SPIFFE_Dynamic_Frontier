<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref } from "vue";
import { api, ApiError } from "../../lib/api";
import { t, pageLang } from "../../lib/i18n";
import { notifyActivity } from "../../lib/session";
import ChoiceMenu from "../ChoiceMenu.vue";

interface Approval {
  id:string; application:string; digest:string; binding:string; status:keyof typeof states;
  expires_at:number; poll_after:number; trace:string; lease_ttl:number;
}
const emit = defineEmits<{ status: [value: string] }>();
const states = {
  pending:"Pendiente de Verify", approved:"Aprobada · credencial SQL emitida", denied:"El Validador ha rechazado la petición.",
  expired:"La petición ha caducado.", changed:"El borrador ha cambiado. Solicita otra aprobación.",
  error:"No se ha podido completar la aprobación. Consulta la traza.",
};
const options = ref<{id:string; label:string}[]>([]);
const selected = ref("");
const approval = ref<Approval>();
const eligible = ref(false);
const busy = ref(true);
const error = ref("");
let timer: ReturnType<typeof setTimeout>;
let closed = false;
const waiting = computed(() => approval.value?.status === "pending");
function show(result: Approval) {
  if (closed) return;
  approval.value = result;
  emit("status", result.status);
  selected.value = result.application;
  clearTimeout(timer);
  if (result.status === "pending") timer = setTimeout(() => perform("consultar"), result.poll_after * 1000);
}
async function load() {
  error.value = ""; busy.value = true;
  try {
    const data = await api.get("/api/ciba/borradores");
    if (closed) return;
    eligible.value = data.eligible;
    options.value = data.drafts.map((d:{id:string;plan:string}) => ({id:d.id,label:d.plan + " · " + d.id.slice(0,8)}));
    selected.value = options.value[0]?.id || "";
    if (data.approval) show(data.approval);
  } catch (e) { error.value = e instanceof ApiError && e.message ? e.message : "No se pudo consultar la sesión CIBA."; }
  finally { busy.value = false; }
}
async function perform(action: "consultar" | "iniciar") {
  if (closed || busy.value) return;
  error.value = ""; busy.value = true;
  notifyActivity();
  try {
    show(await api.post("/api/ciba/" + action, action === "iniciar" ? {application_id:selected.value} : {id:approval.value?.id}));
  } catch (e) { error.value = e instanceof ApiError && e.message ? e.message : "No se pudo consultar la sesión CIBA."; }
  finally { busy.value = false; if (!closed) notifyActivity(); }
}
function resume() {
  if (document.visibilityState === "visible" && waiting.value && !busy.value) {
    clearTimeout(timer);
    perform("consultar");
  }
}
onMounted(() => { document.addEventListener("visibilitychange", resume); load(); });
onBeforeUnmount(() => { closed = true; clearTimeout(timer); document.removeEventListener("visibilitychange", resume); });
</script>
<template>
  <article class="card stack ciba">
    <h2 class="ui">{{ t('Aprobar una solicitud con Verify') }}</h2>
    <p>{{ t('Alice elige un borrador propio. El Validador compara la referencia en Verify y decide desde su cuenta IBM.') }}</p>
    <p v-if="error" class="notice notice-warn" role="alert">{{ t(error) }}
      <button class="btn btn-sm" @click="load">{{ t('Volver a consultar') }}</button></p>
    <p v-else-if="busy && !approval" role="status">{{ t('Consultando…') }}</p>
    <p v-else-if="!eligible" class="notice">{{ t('Entra como Alice con el agente estándar o el de creación de solicitudes.') }}</p>
    <template v-else>
      <template v-if="!waiting">
        <ChoiceMenu v-if="options.length" :label="t('Borrador de Alice')" :options="options" v-model="selected"/>
        <div v-if="selected"><button type="button" class="btn btn-accent" :disabled="busy" @click="perform('iniciar')">{{ t('Solicitar aprobación') }}</button></div>
        <a v-else href="/solicitud">{{ t('Crear una solicitud de prueba') }}</a>
      </template>
      <section v-if="approval" class="stack" aria-live="polite">
        <strong>{{ t(states[approval.status]) }}</strong>
        <span>{{ t('Referencia de Verify') }} <code>{{ approval.binding }}</code></span>
        <p v-if="waiting">{{ t('En Verify, comprueba la referencia y el permiso solicitado. Pulsa Continuar para aprobar o Cancelar para denegar. La primera consulta de estado puede tardar 45 segundos.') }}</p>
        <small v-if="waiting">{{ t('Caduca a las') }} {{ new Date(approval.expires_at*1000).toLocaleTimeString(pageLang()) }} · {{ t('El portal consulta la decisión automáticamente.') }}</small>
        <small v-if="approval.lease_ttl">SQL lease · {{ approval.lease_ttl }} s</small>
        <details><summary>{{ t('Huella del borrador') }}</summary><code>{{ approval.digest }}</code></details>
        <div><a class="btn btn-sm" target="_blank" rel="noopener" :href="'/trazas?id='+approval.trace">{{ t('Abrir traza') }}</a></div>
      </section>
    </template>
  </article>
</template>
<style scoped>
.ciba code {overflow-wrap:anywhere} .ciba section {border-top:1px solid var(--c-line);padding-top:var(--space-3)}
</style>
