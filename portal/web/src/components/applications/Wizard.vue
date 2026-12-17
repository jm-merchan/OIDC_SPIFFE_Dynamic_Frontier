<script setup lang="ts">
// Five-step application form (/solicitud). The draft, its validation and its stable reference live on the
// server session; this island keeps only what the old page kept in its closure (review checkbox, messages).
// Field values travel in POST bodies only: never in the URL, browser storage or the console.
import { computed, onMounted, reactive, ref } from "vue";
import { api, ApiError } from "../../lib/api";
import { t } from "../../lib/i18n";
import { loadSession, notifyActivity } from "../../lib/session";
import SignIn from "../SignIn.vue";
import SuggestedInput from "./SuggestedInput.vue";

interface Plan { id: number; name: string; price: string; price_label: string; description: string }
type Form = Record<string, string> & { plan_id: number };

const TITLES = ["Tarifa", "Dirección de suministro", "Datos del titular", "Cuenta bancaria", "Revisión de la solicitud"];
const DESCRIPTIONS = ["Tres tarifas ficticias para esta demostración.", "Indica la dirección del punto de suministro.",
  "Estos datos se introducen en el formulario, fuera de la conversación.",
  "El titular de la cuenta será el titular de la solicitud. No se realiza ningún cargo.",
  "Comprueba la tarifa, la dirección y los datos del titular. Puedes volver a cualquier paso."];

const phase = ref<"loading" | "signin" | "form" | "saved" | "blocked">("loading");
const signInMessage = ref("");
const blocked = ref("");
const step = ref(0);
const steps = ref<string[]>([]);
const form = reactive<Form>({ plan_id: 1 } as Form);
const suggestions = ref<Record<string, string>>({});
const hints = ref<{ dni: string; iban: string } | null>(null);
const plans = ref<Plan[]>([]);
const busy = ref(false);
const confirmed = ref(false);
const error = ref("");
const deniedTrace = ref("");
const notice = ref("");
const saved = ref({ reference: "", trace: "" });

const plan = computed(() => plans.value.find((p) => p.id === form.plan_id) || plans.value[0]);
const review = computed(() => [
  ["Tarifa", plan.value?.name || ""],
  ["Vivienda", `${form.street}, ${form.number} · ${form.floor}`],
  ["Localidad", `${form.postal_code} · ${form.city}, ${form.province}`],
  ["Titular", form.full_name],
  ["Documento", hints.value?.dni || ""],
  ["Contacto", `${form.email} · ${form.phone}`],
  ["Cuenta", hints.value?.iban || ""],
]);

function apply(state: any) {
  step.value = state.step;
  steps.value = state.steps;
  suggestions.value = state.suggestions;
  hints.value = state.hints;
  Object.assign(form, state.form);
}

/** 401 → sign in again; anything else is shown next to the form and the user may retry. */
function fail(e: unknown) {
  if (e instanceof ApiError && e.status === 401) {
    signInMessage.value = e.message;
    phase.value = "signin";
  } else if (e instanceof ApiError && e.message) {
    error.value = e.message;
    // A refusal by Vault carries the trace that shows which call returned 403.
    deniedTrace.value = e.status === 403 && e.data?.trace ? e.data.trace : "";
  }
  else error.value = t("No se ha podido completar la operación. Vuelve a intentarlo.");
}

onMounted(async () => {
  try {
    if (!(await loadSession()).authenticated) { phase.value = "signin"; return; }
    const state = await api.get("/api/applications/wizard");
    apply(state);
    phase.value = "form";
    // The shell is on screen before the catalogue call, so its spans can be watched in the live call flow.
    busy.value = true;
    notifyActivity();
    plans.value = (await api.get("/api/applications/plans")).plans;
  } catch (e) {
    if (e instanceof ApiError && e.status === 403 && phase.value !== "form") { blocked.value = e.message; phase.value = "blocked"; }
    else fail(e);
  } finally {
    busy.value = false;
    notifyActivity();
  }
});

const top = () => window.scrollTo({ top: 0, behavior: "smooth" });

/** Keep the server draft in step with what was typed, so nothing is lost on reload during this session. */
async function sync() {
  if (busy.value || phase.value !== "form") return;
  try { await api.post("/api/applications/draft", { form: { ...form } }); } catch (e) {
    if (e instanceof ApiError && e.status === 401) fail(e);
  }
}
function accepted() { confirmed.value = false; sync(); }
function choose(id: number) { if (!busy.value) { form.plan_id = id; sync(); } }

async function move(path: string, body: Record<string, unknown>) {
  if (busy.value) return;
  error.value = notice.value = deniedTrace.value = "";
  try {
    apply(await api.post(path, { form: { ...form }, ...body }));
  } catch (e) { fail(e); }
  top();
}
const next = () => move("/api/applications/draft/next", {});
function backTo(index: number) { confirmed.value = false; return move("/api/applications/draft/back", { to: index }); }

async function useDemo() {
  if (busy.value) return;
  error.value = "";
  try {
    apply(await api.post("/api/applications/draft/demo"));
    confirmed.value = false;
    notice.value = t("Datos ficticios cargados. Puedes recorrer y revisar cada paso.");
  } catch (e) { fail(e); }
}

async function save() {
  if (busy.value) return;
  busy.value = true;
  error.value = notice.value = deniedTrace.value = "";
  notifyActivity();
  try {
    saved.value = await api.post("/api/applications/submit", { form: { ...form }, confirmed: confirmed.value });
    for (const key of Object.keys(form)) delete form[key];
    phase.value = "saved";
  } catch (e) { fail(e); } finally {
    busy.value = false;
    notifyActivity();
    top();
  }
}
</script>

<template>
  <p v-if="phase === 'loading'" class="muted" role="status">{{ t('Cargando…') }}</p>
  <SignIn v-else-if="phase === 'signin'" :message="signInMessage" />
  <p v-else-if="phase === 'blocked'" class="notice notice-danger" role="alert">{{ blocked }}</p>

  <section v-else-if="phase === 'saved'" class="card stack success">
    <span class="check" aria-hidden="true">✓</span>
    <h1 class="display page-title">{{ t('Solicitud guardada.') }}</h1>
    <p class="muted">{{ t('Todo listo para continuar la demostración. No se ha contratado ningún suministro.') }}</p>
    <p class="muted">{{ t('La encontrarás en la bandeja con el estado «recibida».') }}</p>
    <p class="mono break">{{ t('Referencia · {reference}', { reference: saved.reference }) }}</p>
    <p>{{ t('Tus datos se han guardado protegidos.') }}</p>
    <a class="btn btn-accent" href="/solicitudes">{{ t('Ver solicitudes') }}</a>
    <a v-if="saved.trace" class="small" :href="'/trazas?id=' + saved.trace" target="_blank" rel="noopener">{{ t('Ver traza de esta solicitud') }}</a>
  </section>

  <section v-else class="stack">
    <header class="stack">
      <h1 class="display page-title">{{ t('Nueva solicitud') }}</h1>
      <p class="page-subtitle">{{ t('Completa los datos y revísalos antes de guardar.') }}</p>
    </header>

    <ol class="steps">
      <li v-for="(title, index) in steps" :key="title">
        <button
          type="button" class="step ui" :class="{ current: index === step, complete: index < step }"
          :aria-current="index === step ? 'step' : undefined" :disabled="index >= step || busy" @click="backTo(index)"
        >
          <span class="step-number">{{ index + 1 }}</span><span class="step-title">{{ t(title) }}</span>
        </button>
      </li>
    </ol>

    <div class="grid">
      <form class="card stack panel" novalidate @submit.prevent="step < 4 ? next() : save()">
        <span class="label">{{ t('PASO {number} DE 5', { number: step + 1 }) }}</span>
        <h2 class="display step-heading">{{ t(TITLES[step]) }}</h2>
        <p class="muted">{{ t(DESCRIPTIONS[step]) }}</p>
        <p v-if="error" class="notice notice-danger" role="alert">
          {{ error }}
          <a v-if="deniedTrace" :href="'/trazas?id=' + deniedTrace" target="_blank" rel="noopener">{{ t('Ver la denegación en la traza') }}</a>
        </p>
        <p v-if="notice" class="notice" role="status">{{ notice }}</p>
        <p v-if="step >= 1 && step <= 3" class="small muted">
          <span aria-hidden="true">⇥ </span>{{ t('Datos ficticios sugeridos. Pulsa Tab en un campo vacío para aceptar y avanzar.') }}
        </p>

        <div v-if="step === 0" class="stack" role="radiogroup" :aria-label="t('Tarifa')">
          <p v-if="!plans.length && busy" class="muted" role="status">{{ t('Cargando…') }}</p>
          <button
            v-for="p in plans" :key="p.id" type="button" role="radio" class="tariff" :class="{ selected: form.plan_id === p.id }"
            :aria-checked="form.plan_id === p.id" :disabled="busy" @click="choose(p.id)"
          >
            <span class="row spread"><span class="ui tariff-name">{{ p.name }}</span><span class="radio" aria-hidden="true"></span></span>
            <span class="tariff-price">{{ p.price_label }}</span>
            <span class="muted">{{ t(p.description) }}</span>
          </button>
        </div>

        <div v-else-if="step === 1" class="form-grid">
          <SuggestedInput v-model="form.street" :label="t('Calle o vía')" :suggestion="suggestions.street" :maxlength="140" wide :disabled="busy" @accept="accepted" @change="sync" />
          <SuggestedInput v-model="form.number" :label="t('Número')" :suggestion="suggestions.number" :maxlength="12" :disabled="busy" @accept="accepted" @change="sync" />
          <SuggestedInput v-model="form.floor" :label="t('Piso y puerta (opcional)')" :suggestion="suggestions.floor" :maxlength="30" :disabled="busy" @accept="accepted" @change="sync" />
          <SuggestedInput v-model="form.postal_code" :label="t('Código postal')" :suggestion="suggestions.postal_code" :maxlength="5" inputmode="numeric" :disabled="busy" @accept="accepted" @change="sync" />
          <SuggestedInput v-model="form.city" :label="t('Localidad')" :suggestion="suggestions.city" :maxlength="80" :disabled="busy" @accept="accepted" @change="sync" />
          <SuggestedInput v-model="form.province" :label="t('Provincia')" :suggestion="suggestions.province" :maxlength="80" wide :disabled="busy" @accept="accepted" @change="sync" />
        </div>

        <div v-else-if="step === 2" class="form-grid">
          <SuggestedInput v-model="form.full_name" :label="t('Nombre y apellidos')" :suggestion="suggestions.full_name" :maxlength="120" wide :disabled="busy" @accept="accepted" @change="sync" />
          <SuggestedInput v-model="form.dni" :label="t('DNI o NIE')" :suggestion="suggestions.dni" :maxlength="12" button :disabled="busy" @accept="accepted" @change="sync" />
          <SuggestedInput v-model="form.phone" :label="t('Teléfono')" :suggestion="suggestions.phone" :maxlength="18" inputmode="tel" :disabled="busy" @accept="accepted" @change="sync" />
          <SuggestedInput v-model="form.email" :label="t('Correo electrónico')" :suggestion="suggestions.email" :maxlength="160" type="email" wide :disabled="busy" @accept="accepted" @change="sync" />
        </div>

        <div v-else-if="step === 3" class="stack">
          <p class="ui break">{{ form.full_name }}</p>
          <SuggestedInput v-model="form.iban" :label="t('IBAN español')" :suggestion="suggestions.iban" :maxlength="34" button :disabled="busy" @accept="accepted" @change="sync" />
          <p class="small muted">{{ t('Usaremos los cuatro últimos dígitos para identificar la cuenta en las consultas.') }}</p>
          <label class="field">
            <span>{{ t('Nota (opcional)') }}</span>
            <textarea v-model="form.note" class="textarea" maxlength="500" :disabled="busy" @change="sync"></textarea>
          </label>
        </div>

        <div v-else class="stack">
          <dl class="review">
            <div v-for="[label, value] in review" :key="label" class="review-item">
              <dt class="label">{{ t(label) }}</dt>
              <dd class="break">{{ value }}</dd>
            </div>
          </dl>
          <label class="row consent">
            <input v-model="confirmed" type="checkbox" :disabled="busy" />
            <span>{{ t('He revisado los datos de esta solicitud de demostración.') }}</span>
          </label>
        </div>

        <div class="actions">
          <button v-if="step" type="button" class="btn" :disabled="busy" @click="backTo(step - 1)">{{ t('Atrás') }}</button>
          <button v-if="step < 4" type="submit" class="btn btn-accent" :disabled="busy">{{ t('Continuar') }} <span aria-hidden="true">→</span></button>
          <button v-else type="submit" class="btn btn-accent" :disabled="busy">{{ busy ? t('Guardando…') : t('Guardar solicitud') }}</button>
        </div>
      </form>

      <aside class="card-flat stack summary">
        <span class="label">{{ t('TU ELECCIÓN') }}</span>
        <template v-if="plan">
          <p class="display summary-name">{{ plan.name }}</p>
          <p class="display summary-price">{{ plan.price }}</p>
          <p class="small muted">{{ t('€/kWh · precio ficticio') }}</p>
        </template>
        <button type="button" class="btn btn-block" :disabled="busy" @click="useDemo">{{ t('Usar datos de prueba') }}</button>
        <p class="small muted">{{ t('Solo laboratorio. Esta solicitud no es un contrato ni una orden de cobro.') }}</p>
      </aside>
    </div>
    <p class="small muted">{{ t('Puedes volver atrás sin perder lo que has escrito durante esta sesión.') }}</p>
  </section>
</template>

<style scoped>
.steps { list-style: none; margin: 0; padding: 0; display: flex; gap: var(--space-2); }
.steps li { flex: 1; min-width: 0; }
.step {
  width: 100%; display: flex; align-items: center; gap: var(--space-2); padding: var(--space-2);
  border: 0; border-radius: var(--radius-md); background: transparent; color: var(--c-text-3);
  font-size: var(--type-scale-xs); cursor: pointer; min-width: 0;
}
.step:disabled { cursor: default; }
.step.current { background: var(--c-surface-2); color: var(--c-text); }
.step.complete { color: var(--c-text); }
.step-number {
  flex: none; width: 1.7rem; height: 1.7rem; display: grid; place-items: center;
  border: 1px solid transparent; border-radius: 50%;
}
.current .step-number { background: var(--color-accent); color: var(--color-accent-ink); border-color: transparent; }
.complete .step-number { background: var(--c-surface-2); }
.step-title { min-width: 0; overflow: hidden; text-overflow: ellipsis; }

.grid { display: grid; grid-template-columns: minmax(0, 1fr) 18rem; gap: var(--space-6); align-items: start; }
.panel { min-width: 0; }
.step-heading { font-size: var(--type-scale-lg); line-height: var(--type-leading-snug); }
.form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--space-4); }
.tariff {
  display: flex; flex-direction: column; gap: var(--space-2); width: 100%; text-align: left; cursor: pointer;
  padding: var(--space-4); border: 1px solid transparent; border-radius: var(--radius-md); background: var(--c-bg);
}
.tariff.selected { background: var(--c-surface-2); border-color: var(--color-accent-strong); box-shadow: inset 0 0 0 1px var(--color-accent-strong); }
.tariff-name, .tariff-price { font-size: var(--type-scale-lg); }
.radio { width: 1.1rem; height: 1.1rem; border-radius: 50%; border: 2px solid var(--c-text-3); flex: none; }
.selected .radio { border-color: var(--color-accent-strong); background: radial-gradient(var(--color-accent-strong) 45%, transparent 50%); }
.review { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0 var(--space-6); }
.review-item { padding: var(--space-4) 0; border-bottom: 1px solid var(--c-border); min-width: 0; }
.consent { flex-wrap: nowrap; align-items: flex-start; cursor: pointer; }
.consent input { margin-top: 0.35em; flex: none; accent-color: var(--color-accent-strong); }
.actions { display: flex; justify-content: flex-end; gap: var(--space-3); border-top: 1px solid var(--c-border); padding-top: var(--space-6); margin-top: var(--space-4); }
.summary { position: sticky; top: var(--space-6); padding: var(--space-6); border-radius: var(--radius-card); }
.summary-name { font-size: var(--type-scale-lg); line-height: var(--type-leading-snug); }
.summary-price { font-size: var(--type-scale-2xl); }
.success { align-items: center; text-align: center; padding: var(--space-12) var(--space-6); }
.check {
  width: 3.5rem; height: 3.5rem; display: grid; place-items: center; border-radius: 50%;
  background: var(--color-accent); color: var(--color-accent-ink); font-size: var(--type-scale-xl);
}
@media (max-width: 850px) {
  .grid { grid-template-columns: minmax(0, 1fr); }
  .summary { position: static; }
  .steps { gap: var(--space-1); }
  .step { flex-direction: column; padding: var(--space-2) 0; }
  .step-title { max-width: 100%; }
}
@media (max-width: 520px) {
  .form-grid, .review { grid-template-columns: minmax(0, 1fr); }
  .actions .btn-accent { flex: 1; }
}
</style>
