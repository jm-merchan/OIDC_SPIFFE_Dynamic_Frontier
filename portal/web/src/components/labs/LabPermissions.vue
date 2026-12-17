<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { api, ApiError } from "../../lib/api";
import { locale, pageLang, t } from "../../lib/i18n";
import Modal from "../applications/Modal.vue";
import ChoiceMenu from "../ChoiceMenu.vue";
import PermissionLayers from "../trace/PermissionLayers.vue";

type Layer = "human" | "ceiling" | "agent" | "rar";
type Scenario = "autonomo" | "rar" | "revocacion" | "deshabilitar" | "eliminar"
  | "registro-deshabilitar" | "registro-baja" | "registro-escalada" | "registro-cruzadas" | "registro-techo"
  | "rar-permitidos" | "rar-prohibidos" | "rar-obligatorios" | "rar-combinados" | "rar-transform" | "rar-revelado" | "revocacion-sql" | "ciba";
interface Principal { name: string; policy?: string; hcl?: string; policies?: {name: string; hcl: string}[] }
interface Variant { id: string; label: string; rar: Record<string, unknown>[] }
interface Context {
  id: string; label: string; mode: "obo" | "agent";
  human: Principal | null; ceiling: Principal | null; agent: Principal | null;
  variants: Variant[];
}
interface Permissions {
  scenario: Scenario; namespace: string; checked_at: string;
  agent?: Principal; contexts?: Context[];
  operator: (Principal & {routes: {method: string; path: string}[]}) | null;
  variants?: Variant[];
  comparison?: {path: string; parameters: Record<string, unknown>; baseline_http: number;
    cases: {id: string; label: string; payload: Record<string, unknown>; allowed: boolean}[]};
}

const props = defineProps<{scenario: Scenario}>();
const emit = defineEmits<{expired: []; permissions: [data: Permissions | null]}>();
const data = ref<Permissions | null>(null);
const loading = ref(false);
const error = ref("");
const selected = ref<Layer | "operator" | null>(null);
const contextId = ref("");
const contexts = computed<Context[]>(() => {
  const perms = data.value;
  if (!perms) return [];
  if (perms.contexts) return perms.contexts.map(item => ({...item, label: t(item.label)}));
  if (!perms.agent || !["autonomo","rar","revocacion","deshabilitar","eliminar"].includes(props.scenario)) return [];
  return [{id: "agent", label: t("Agente autónomo"), mode: "agent", human: null, ceiling: null,
    agent: perms.agent, variants: perms.variants || []}];
});
const context = computed(() => contexts.value.find(item => item.id === contextId.value) || contexts.value[0]);
const caseId = ref("");
const comparisonCase = computed(() => data.value?.comparison?.cases.find(item => item.id === caseId.value) || data.value?.comparison?.cases[0]);
const variantId = ref("");
const variant = computed(() => context.value?.variants.find(item => item.id === variantId.value) || context.value?.variants[0]);
const date = new Intl.DateTimeFormat(locale(pageLang()), {dateStyle: "medium", timeStyle: "medium"});
let controller: AbortController | undefined;

const layerKeys = computed<Layer[]>(() => context.value?.mode === "obo" ? ["human", "ceiling", "rar"] : ["agent", "rar"]);
const diagram = computed(() => {
  const delegated = context.value?.mode === "obo";
  return { mode: context.value?.mode || "agent", layers: {
    human: delegated ? "applied" : "unused", ceiling: delegated ? "applied" : "unused",
    agent: delegated ? "unused" : "applied", rar: "applied",
  } } as const;
});
function selectContext(id: string) {
  contextId.value = id;
  variantId.value = "";
  selected.value = null;
}
const labels: Record<Layer, string> = {
  human: "Políticas humanas", ceiling: "Techo del agente", agent: "Políticas del agente", rar: "Authorization details",
};
const notes: Record<Scenario, string> = {
  ciba: "Vault evalúa la identidad del Validador, el techo de serie-ciba y el RAR de la aprobación.",
  autonomo: "El RAR pide las dos rutas KV. La política del agente concede lectura solo en la ruta permitida.",
  rar: "Las variantes usan la misma política de Transit. Selecciona un RAR para ver qué parámetros admite cada token.",
  revocacion: "El AppRole revoca el JWT A por su identificador. Vault puede denegar A aunque su política y su RAR sigan permitiendo la lectura. B sirve de control.",
  deshabilitar: "El AppRole cambia el estado de la entidad. La política y el RAR siguen concediendo la lectura. El mismo JWT permite comprobar el efecto de deshabilitar y reactivar la entidad.",
  eliminar: "El AppRole elimina la entidad dedicada. El RAR sigue incluyendo la lectura. El mismo JWT permite comprobar si Vault puede resolver la identidad del agente después de eliminarla y al restaurarla.",
  "revocacion-sql": "El lector solicita una credencial dinámica en nombre de la persona. El operador interviene sobre el acceso en Vault. Las llamadas a MySQL muestran si aún se puede usar la credencial emitida.",
  "rar-permitidos": "Consulta la política de la persona, el techo del agente y los valores que admite el RAR para esta petición.",
  "rar-prohibidos": "El RAR restringe determinados parámetros o valores. Revisa la regla junto a la política de la persona y el techo del agente.",
  "rar-obligatorios": "El RAR exige que la petición incluya determinados campos. El detalle del token permite identificar cuáles.",
  "rar-combinados": "Compara en el mismo RAR los parámetros exigidos, los valores admitidos y los prohibidos.",
  "rar-transform": "Consulta qué operación de Transform pide el token y qué parámetros acotan su uso.",
  "rar-revelado": "Consulta los permisos de la persona y el techo del agente que intervienen al solicitar el revelado.",
  "registro-deshabilitar": "Alice o Bob delega en el lector. El operador deshabilita temporalmente su entidad. Compara los accesos mientras está deshabilitada y después de reactivarla.",
  "registro-baja": "El operador da de baja al lector en Agent Registry y restaura su registro. La traza muestra si Vault admite el token delegado en cada estado.",
  "registro-escalada": "Compara la ruta que permite el techo del lector con la ruta adicional solicitada en el RAR. Vault también evalúa los permisos de la persona.",
  "registro-cruzadas": "Compara quién presenta el token y qué permisos aporta. El lector puede actuar en nombre de la persona o solicitar un token propio.",
  "registro-techo": "Compara el techo original del lector con el que aplica el operador durante la prueba. El RAR sigue solicitando la misma lectura.",
};
const panelTitle = computed(() => selected.value === "operator" ? t("Operador del laboratorio") : selected.value ? t(labels[selected.value]) : "");
const principal = computed(() => {
  if (selected.value === "operator") return data.value?.operator;
  if (selected.value && selected.value !== "rar") return context.value?.[selected.value];
  return null;
});
const policies = computed(() => {
  const identity = principal.value;
  if (!identity) return [];
  return identity.policies ?? (identity.policy || identity.hcl ? [{name: identity.policy || "", hcl: identity.hcl || ""}] : []);
});
const aclNote = computed(() => {
  if (selected.value === "operator") return "Este AppRole se autentica con su propio token para las operaciones administrativas. Vault evalúa su política en cada llamada.";
  if (selected.value === "human" && props.scenario === "ciba") return notes.ciba;
  if (selected.value === "human") return "En una delegación, Vault evalúa los permisos de la persona que inició sesión en Verify.";
  if (selected.value === "ceiling") return "El techo registrado en Vault limita las rutas y capacidades que el agente puede usar en nombre de la persona.";
  return "El agente usa esta política de Vault junto con el RAR de su token.";
});

async function load() {
  controller?.abort();
  const request = new AbortController();
  controller = request;
  loading.value = true; error.value = ""; data.value = null;
  selectContext("");
  emit("permissions", null);
  try {
    const permissions: Permissions = await api.get("/api/laboratorio/" + props.scenario + "/permisos", request.signal);
    if (request.signal.aborted) return;
    data.value = permissions;
    emit("permissions", permissions);
    caseId.value = "";
    selectContext("");
  } catch (e) {
    if (request.signal.aborted) return;
    if (e instanceof ApiError && e.status === 401) emit("expired");
    else error.value = t("No se pudieron consultar los permisos de este escenario.");
  } finally { if (!request.signal.aborted) loading.value = false; }
}
watch(() => props.scenario, load, {immediate: true});
onBeforeUnmount(() => controller?.abort());
</script>

<template>
  <aside id="quien-interviene" class="identities stack" aria-labelledby="lab-identities-title">
    <details open class="permission-module">
      <summary><h2 id="lab-identities-title" class="ui">{{ t('Quién interviene en Vault') }}</h2></summary>
      <div class="stack permission-content">
    <p class="small">{{ t(notes[scenario]) }}</p>
    <p v-if="loading" class="small" role="status">{{ t('Consultando las políticas…') }}</p>
    <div v-else-if="error" class="stack"><p class="notice notice-warn" role="alert">{{ error }}</p>
      <div><button type="button" class="btn btn-sm" @click="load">{{ t('Volver a consultar') }}</button></div></div>
    <template v-else-if="data">
      <template v-if="context">
        <ChoiceMenu v-if="contexts.length > 1" :label="t('Contexto de permisos')" :model-value="context.id"
                    :options="contexts" @update:model-value="selectContext"/>
        <p v-else class="small mode">{{ context.label }}</p>
        <PermissionLayers :layers="diagram" plain selectable :selected="selected || undefined" @select="selected = $event"/>
        <ul class="owners">
          <li v-for="key in layerKeys" :key="key"><button type="button" class="identity" :class="'is-'+key" aria-haspopup="dialog" @click="selected = key">
            <span class="swatch" aria-hidden="true"></span><span class="text"><small>{{ t(labels[key]) }}</small>
              <strong>{{ key === 'rar' ? t('RAR de este escenario') : context[key]?.name || t('Sin política asignada') }}</strong></span><span aria-hidden="true">›</span>
          </button></li>
        </ul>
      </template>
      <p v-else class="notice notice-warn" role="alert">{{ t('No se pudieron consultar los permisos de este escenario.') }}</p>
      <div v-if="data.operator" class="operator">
        <button type="button" class="identity" aria-haspopup="dialog" @click="selected = 'operator'">
          <span class="text"><small>{{ t('Operador del laboratorio') }} · AppRole</small><strong>{{ data.operator.name }}</strong></span><span aria-hidden="true">›</span>
        </button>
      </div>
      <p class="small muted break">{{ data.namespace }} · {{ date.format(new Date(data.checked_at)) }}</p>
    </template>

      </div>
    </details>

    <Modal v-if="selected" :title="panelTitle" @close="selected = null">
      <p v-if="selected === 'human' && context?.mode === 'agent'">{{ t('Verify identifica a Alice o Bob para entrar en el portal. Las llamadas de este escenario usan el token propio del agente.') }}</p>
      <p v-else-if="selected === 'ceiling' && context?.mode === 'agent'">{{ t('El techo limita las operaciones delegadas. En este escenario, el agente usa Client Credentials y actúa con sus propias políticas.') }}</p>
      <p v-else-if="selected === 'agent' && context?.mode === 'obo'">{{ t('El agente actúa en nombre de la persona. Intervienen los permisos de la persona, el techo del registro y el RAR.') }}</p>
      <template v-else-if="context && selected === 'rar'">
        <p>{{ t('Este es el detalle de autorización que el agente solicita a Verify para la variante elegida.') }}</p>
        <ChoiceMenu v-if="context.variants.length > 1" :label="t('Variante del RAR')" :model-value="variant?.id"
                    :options="context.variants" @update:model-value="variantId = $event"/>
        <template v-if="variant"><strong v-if="context.variants.length === 1" class="ui">{{ variant.label }}</strong>
          <pre tabindex="0" aria-label="authorization_details"><code>{{ JSON.stringify(variant.rar, null, 2) }}</code></pre></template>
        <section v-if="data?.comparison" class="comparison stack">
          <h3 class="ui">{{ t('Comparación de parámetros') }}</h3>
          <code class="break">{{ data.comparison.path }}</code>
          <p class="small">{{ t('Control previsto sin restringir los parámetros del token') }} · HTTP {{ data.comparison.baseline_http }}</p>
          <details><summary>{{ t('Reglas de parámetros') }}</summary>
            <pre tabindex="0"><code>{{ JSON.stringify(data.comparison.parameters, null, 2) }}</code></pre>
          </details>
          <ChoiceMenu v-if="data.comparison.cases.length" :label="t('Petición de ejemplo')" :model-value="comparisonCase?.id"
                      :options="data.comparison.cases" @update:model-value="caseId = $event"/>
          <template v-if="comparisonCase">
            <pre tabindex="0" :aria-label="t('Cuerpo de ejemplo')"><code>{{ JSON.stringify(comparisonCase.payload, null, 2) }}</code></pre>
            <p class="small">{{ t(comparisonCase.allowed ? 'El cuerpo cumple las reglas del RAR.' : 'El cuerpo incumple las reglas del RAR.') }}</p>
          </template>
        </section>
      </template>
      <template v-else-if="data && principal">
        <p>{{ t(aclNote) }}</p>
        <strong class="ui break">{{ principal.name }}</strong>
        <div v-for="policy in policies" :key="policy.name" class="stack">
          <code v-if="policy.name" class="break">{{ policy.name }}</code>
          <pre v-if="policy.hcl.trim()" tabindex="0" :aria-label="t('Política HCL')"><code>{{ policy.hcl }}</code></pre>
          <p v-else class="small">{{ t('Esta política no contiene reglas HCL.') }}</p>
        </div>
        <p v-if="!policies.length" class="notice">{{ t('ACL vacía. Esta identidad no tiene reglas propias que concedan acceso a los datos del laboratorio.') }}</p>
        <template v-if="selected === 'operator' && data.operator?.routes.length">
          <h3 class="ui">{{ t('Rutas administrativas del escenario') }}</h3>
          <ul class="routes"><li v-for="route in data.operator.routes" :key="route.method + route.path"><code>{{ route.method }} {{ route.path }}</code></li></ul>
          <p class="small">{{ t('Si Vault deniega un paso del operador, consulta el HTTP de esa fila antes de interpretar el acceso del agente.') }}</p>
        </template>
      </template>
      <p v-else-if="context && selected === 'agent'" class="notice">{{ t('ACL vacía. Esta identidad no tiene reglas propias que concedan acceso a los datos del laboratorio.') }}</p>
      <p v-else-if="loading" role="status">{{ t('Consultando las políticas…') }}</p>
      <div v-else-if="error" class="stack"><p role="alert">{{ error }}</p><button class="btn btn-sm" @click="load">{{ t('Volver a consultar') }}</button></div>
      <form method="dialog"><button class="btn btn-sm">{{ t('Cerrar') }}</button></form>
    </Modal>
  </aside>
</template>

<style scoped>
.identities { background:var(--c-surface); border-radius:var(--radius-md); padding:var(--space-4); gap:var(--space-3); min-width:0; scroll-margin-top:var(--space-3); }
.identities .mode {color:var(--c-text-2);font-weight:var(--type-weight-ui)}
.identities .muted {color:var(--c-text-2)}
.is-human .swatch { background:var(--layer-human); }.is-ceiling .swatch { background:var(--layer-ceiling); }
.permission-module > summary { cursor:pointer; }
.permission-module > summary h2 { display:inline; }
.permission-content { margin-top:var(--space-3); }
.comparison { border-top:1px solid var(--c-border); padding-top:var(--space-4); min-width:0; }
.identities h2 { font-size:var(--type-scale-base); }
.owners, .routes { list-style:none; padding:0; margin:0; display:grid; gap:var(--space-1); }
.identity { display:flex; align-items:center; gap:var(--space-3); width:100%; min-width:0; border:0; border-radius:var(--radius-sm); background:transparent; color:var(--c-text); text-align:left; padding:var(--space-2); cursor:pointer; }
.identity:hover,.identity:focus-visible { background:var(--c-surface-2); }
.text { flex:1; display:grid; min-width:0; overflow-wrap:anywhere; }
.text small { color:var(--c-text-2); }
.swatch { flex:none; width:.65rem; height:.65rem; border-radius:50%; }
.is-agent .swatch { background:var(--layer-agent); }.is-rar .swatch { background:var(--layer-rar); }
.operator { border-top:1px solid var(--c-border); padding-top:var(--space-2); }
.routes li { overflow-wrap:anywhere; }
</style>
