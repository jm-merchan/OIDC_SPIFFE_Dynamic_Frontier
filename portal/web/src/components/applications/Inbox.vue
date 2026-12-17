<script setup lang="ts">
// Shared lab inbox (/solicitudes): the same masked projection for every profile. "Revelar datos" always asks
// Vault with the user's identity; a writer sees the real denial, a supervisor the clear fields, which
// exist in the page only while the dialog is open.
import { onMounted, ref } from "vue";
import { api, ApiError } from "../../lib/api";
import { t } from "../../lib/i18n";
import { loadSession, notifyActivity } from "../../lib/session";
import SignIn from "../SignIn.vue";
import Modal from "./Modal.vue";

interface Row {
  application_id: string; plan_name: string; status: string; created_at: string;
  dni_hint: string; iban_hint: string;
}
interface Inbox { supervisor: boolean; trace: string; rows: Row[] }

const phase = ref<"loading" | "signin" | "blocked" | "ready">("loading");
const signInMessage = ref("");
const blocked = ref("");
const inbox = ref<Inbox | null>(null);
const trace = ref("");
const busy = ref(false);
const message = ref("");
const revealed = ref<{ label: string; value: string }[] | null>(null);
const denied = ref<{ title: string; message: string; trace: string } | null>(null);

function signIn(text: string) { signInMessage.value = text; phase.value = "signin"; }

/** Keep the trace link on the operation just completed, including failures and the PDF route's own trace. */
async function refreshTrace() {
  try { trace.value = (await loadSession(true)).last_trace || trace.value; } catch { /* keep the previous link */ }
}

async function load() {
  if (busy.value) return;
  busy.value = true;
  message.value = "";
  notifyActivity();
  try {
    inbox.value = await api.get("/api/applications");
    trace.value = inbox.value!.trace;
    phase.value = "ready";
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) signIn(e.message);
    else if (e instanceof ApiError && e.status === 409 && inbox.value) message.value = e.message;
    else {
      blocked.value = (e instanceof ApiError && e.message) || t("No se ha podido consultar Vault. Vuelve a intentarlo.");
      phase.value = "blocked";
    }
  } finally {
    busy.value = false;
    notifyActivity();
  }
}

async function reveal(reference: string) {
  if (busy.value) return;
  busy.value = true;
  message.value = "";
  notifyActivity();
  try {
    const result = await api.post("/api/applications/reveal", { application_id: reference });
    revealed.value = result.fields;
    trace.value = result.trace || trace.value;
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) signIn(e.message);
    else if (e instanceof ApiError && e.data?.denied) denied.value = e.data;
    else message.value = (e instanceof ApiError && e.message) || t("No se ha podido consultar Vault. Vuelve a intentarlo.");
    await refreshTrace();
  } finally {
    busy.value = false;
    notifyActivity();
  }
}

onMounted(async () => {
  try {
    if (!(await loadSession()).authenticated) { phase.value = "signin"; return; }
  } catch { phase.value = "signin"; return; }
  await load();
});
</script>

<template>
  <p v-if="phase === 'loading'" class="muted" role="status">{{ t('Cargando…') }}</p>
  <SignIn v-else-if="phase === 'signin'" :message="signInMessage" />
  <p v-else-if="phase === 'blocked'" class="notice notice-danger" role="alert">{{ blocked }}</p>

  <section v-else-if="inbox" class="stack">
    <header class="stack">
      <h1 class="display page-title">{{ t('Solicitudes') }}</h1>
      <p class="page-subtitle">{{ t('Bandeja compartida del laboratorio. Los datos personales se muestran enmascarados hasta que Vault autoriza revelarlos.') }}</p>
    </header>
    <div class="row">
      <a class="btn btn-accent" href="/solicitud">{{ t('Nueva solicitud') }}</a>
      <button type="button" class="btn" :disabled="busy" @click="load">{{ t('Actualizar') }}</button>
      <span class="pill">{{ inbox.supervisor ? t('Puede revelar datos') : t('Lectura enmascarada') }}</span>
    </div>
    <p v-if="message" class="notice notice-warn" role="alert">{{ message }}</p>

    <div v-if="!inbox.rows.length" class="card stack">
      <h2 class="ui empty-title">{{ t('Todavía no hay solicitudes en esta bandeja.') }}</h2>
      <p class="muted">{{ t('Alice puede crear una solicitud desde el formulario.') }}</p>
    </div>
    <template v-else>
      <div class="list">
        <article v-for="row in inbox.rows" :key="row.application_id" class="card stack request">
          <div class="row spread">
            <h2 class="ui plan">{{ row.plan_name }}</h2>
            <span class="pill">{{ t(row.status) }}</span>
          </div>
          <p class="mono break">{{ t('Referencia · {reference}', { reference: row.application_id }) }}</p>
          <p class="small muted">{{ row.created_at }}</p>
          <dl class="hints">
            <div class="row spread"><dt class="muted">{{ t('DNI / NIE') }}</dt><dd>{{ row.dni_hint }}</dd></div>
            <div class="row spread"><dt class="muted">{{ t('IBAN') }}</dt><dd>{{ row.iban_hint }}</dd></div>
          </dl>
          <p class="small muted">{{ t('Titular, contacto y dirección protegidos') }}</p>
          <div><button type="button" class="btn btn-sm" :disabled="busy" @click="reveal(row.application_id)">{{ t('Revelar datos') }}</button></div>
        </article>
      </div>
      <a v-if="trace" class="small" :href="'/trazas?id=' + trace" target="_blank" rel="noopener">{{ t('Ver última traza') }}</a>
    </template>

    <Modal v-if="denied" :title="t(denied.title)" @close="denied = null">
      <p class="muted">{{ t(denied.message) }}</p>
      <a v-if="denied.trace" :href="'/trazas?id=' + denied.trace" target="_blank" rel="noopener">{{ t('Ver la petición y la denegación') }}</a>
      <div><button type="button" class="btn btn-accent" @click="denied = null">{{ t('Entendido') }}</button></div>
    </Modal>

    <Modal v-if="revealed" :title="t('Datos de la solicitud')" @close="revealed = null">
      <p class="muted">{{ t('Vault ha autorizado esta consulta con tu identidad.') }}</p>
      <dl>
        <div v-for="field in revealed" :key="field.label" class="revealed">
          <dt class="label">{{ t(field.label) }}</dt>
          <dd class="break">{{ field.value }}</dd>
        </div>
      </dl>
      <a v-if="trace" :href="'/trazas?id=' + trace" target="_blank" rel="noopener">{{ t('Ver la traza de autorización') }}</a>
      <div><button type="button" class="btn btn-accent" @click="revealed = null">{{ t('Ocultar y cerrar') }}</button></div>
    </Modal>
  </section>
</template>

<style scoped>
.list { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-6); }
.request { gap: var(--space-2); min-width: 0; }
.plan, .empty-title { font-size: var(--type-scale-lg); line-height: var(--type-leading-snug); }
.hints { display: grid; gap: var(--space-2); border-top: 1px solid var(--c-border); padding-top: var(--space-4); margin-top: var(--space-2); }
.revealed { padding: var(--space-3) 0; border-bottom: 1px solid var(--c-border); }
@media (max-width: 850px) { .list { grid-template-columns: minmax(0, 1fr); } }
</style>
