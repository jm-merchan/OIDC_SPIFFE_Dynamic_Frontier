<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { t, pageLang, locale } from "../../lib/i18n";
import { api, ApiError } from "../../lib/api";
import { loadSession } from "../../lib/session";
import Modal from "../applications/Modal.vue";
import PermissionLayers from "../trace/PermissionLayers.vue";

type Key = "human" | "ceiling" | "agent" | "rar";
interface Policy { name: string; hcl: string; source: string; available: boolean }
interface Identity { name: string; policies: Policy[]; message: string }
interface Identities { human: Identity; ceiling: Identity; agent: Identity; checked_at: string }

const obo = {
  mode: "obo",
  layers: { human: "applied", ceiling: "applied", agent: "unused", rar: "applied" },
} as const;

const layers = {
  human: {
    title: "Políticas humanas", owner: "Persona con sesión",
    description: "Vault identifica a la persona mediante el token delegado y aplica las políticas de sus grupos.",
    empty: "La consulta devuelve una lista vacía de políticas humanas.",
  },
  ceiling: {
    title: "Techo del agente", owner: "Registro del agente",
    description: "Las políticas de techo de Agent Registry limitan las acciones que el agente puede realizar por la persona.",
    empty: "La consulta devuelve una lista vacía de políticas de techo.",
  },
  agent: {
    title: "Políticas de la entidad", owner: "Entidad del agente",
    description: "Estas políticas pertenecen al agente cuando actúa por sí mismo. En esta delegación, Vault utiliza el techo del registro.",
    empty: "La entidad del agente tiene cero políticas directas asignadas.",
  },
  rar: {
    title: "Authorization details", owner: "Permisos de esta operación",
    description: "Lumen pide a IBM Verify un token delegado con las rutas y capacidades que necesita la operación. Vault comprueba la ruta y la capacidad de cada llamada contra ese RAR.",
    empty: "",
  },
};
const identities = ref<Identities | null>(null);
const state = ref<"cargando" | "sesion" | "anonimo" | "error">("cargando");
const selected = ref<Key | null>(null);
const section = ref<HTMLElement | null>(null);
const anchor = "#quien-interviene";
let highlight: Animation | undefined;

function highlightTarget() {
  const target = section.value;
  if (!target || location.hash !== anchor) return;
  highlight?.cancel();
  const ring = "0 0 0 2px var(--color-accent), 0 0 8px 2px color-mix(in srgb, var(--color-accent) 28%, transparent)";
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  highlight = target.animate(
    reduced ? [{ boxShadow: ring }, { boxShadow: ring }] : [
      { boxShadow: ring, offset: 0 }, { boxShadow: ring, offset: 0.3 },
      { boxShadow: "0 0 0 2px transparent, 0 0 8px 2px transparent" },
    ],
    { duration: reduced ? 1800 : 2400, easing: "ease-out" },
  );
}

function repeatAnchor(event: MouseEvent) {
  if (event.defaultPrevented || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  const link = event.target instanceof Element && event.target.closest<HTMLAnchorElement>("a[href]");
  if (link && location.hash === anchor && link.href === location.href) highlightTarget();
}
const panel = computed(() => selected.value ? layers[selected.value] : null);
const identity = computed(() => selected.value && selected.value !== "rar" ? identities.value?.[selected.value] : null);
const verified = computed(() => {
  const value = identities.value?.checked_at;
  if (!value) return "";
  const time = new Date(value);
  return Number.isNaN(time.getTime()) ? "" : time.toLocaleString(locale(pageLang()));
});

let revision = 0;
async function load(refresh = false) {
  const request = ++revision;
  state.value = "cargando";
  identities.value = null;
  try {
    const session = await loadSession(refresh);
    if (request !== revision) return;
    if (!session.authenticated) {
      state.value = "anonimo";
      return;
    }
    const result = await api.get("/api/session/identities");
    if (request === revision) {
      identities.value = result;
      state.value = "sesion";
    }
  } catch (error) {
    if (request === revision) state.value = error instanceof ApiError && error.status === 401 ? "anonimo" : "error";
  }
}
function authChanged(event: Event) {
  if ((event as CustomEvent<boolean>).detail === false) {
    revision++;
    identities.value = null;
    state.value = "anonimo";
  }
}
onMounted(() => {
  window.addEventListener("lumen:auth", authChanged);
  window.addEventListener("hashchange", highlightTarget);
  document.addEventListener("click", repeatAnchor);
  if (location.hash === anchor) requestAnimationFrame(() => {
    section.value?.scrollIntoView({ block: "start" });
    highlightTarget();
  });
  load();
});
onBeforeUnmount(() => {
  revision++;
  highlight?.cancel();
  window.removeEventListener("hashchange", highlightTarget);
  document.removeEventListener("click", repeatAnchor);
  window.removeEventListener("lumen:auth", authChanged);
});
</script>

<template>
  <section ref="section" id="quien-interviene" class="identities" aria-labelledby="identities-title" tabindex="-1">
    <h2 id="identities-title" class="ui">{{ t('Quién interviene en Vault') }}</h2>
    <p class="small">{{ t('Para autorizar una llamada delegada, Vault exige que coincidan el permiso de la persona, el techo del agente y el RAR de la operación.') }}</p>
    <PermissionLayers :layers="obo" plain selectable :selected="selected || undefined" @select="selected = $event"/>
    <ul class="who">
      <li v-for="(layer, key) in layers" :key="key">
        <button type="button" class="identity" :class="'is-' + key" aria-haspopup="dialog" @click="selected = key">
          <span class="swatch" aria-hidden="true"></span>
          <span class="text"><span class="small muted">{{ t(layer.title) }}</span><span class="small ui break">{{ (key !== "rar" && identities?.[key]?.name) || t(layer.owner) }}</span></span>
          <span class="chev" aria-hidden="true">›</span>
        </button>
      </li>
    </ul>
    <p v-if="state === 'anonimo'" class="small muted"><a href="/auth/login">{{ t('Entra con Verify para consultar tus políticas y su HCL.') }}</a></p>
    <p v-else-if="state === 'cargando'" class="small muted" role="status">{{ t('Consultando las políticas de la sesión…') }}</p>
    <div v-else-if="state === 'error'" class="small muted" role="status">
      <p>{{ t('No se han podido consultar las políticas de la sesión.') }}</p>
      <button class="btn btn-sm" type="button" @click="load(true)">{{ t('Volver a consultar') }}</button>
    </div>

    <Modal v-if="panel && selected" :title="identity?.name ? t(panel.title) + ' · ' + identity.name : t(panel.title)" @close="selected = null">
      <p>{{ t(panel.description) }}</p>
      <template v-if="selected === 'rar'">
        <p>{{ t('Comparar tarifas requiere {capability} sobre {path}. Para guardar una solicitud, el mismo token incluye cuatro rutas.', {capability: 'read', path: 'database/creds/chatbot-readonly'}) }}</p>
        <ul class="rar-routes">
          <li><code>read</code> · <code>database/creds/chatbot-readwrite</code></li>
          <li><code>update</code> · <code>transit/encrypt/lumen-applications</code></li>
          <li><code>update</code> · <code>transform/encode/lumen-dni</code></li>
          <li><code>update</code> · <code>transform/encode/lumen-iban</code></li>
        </ul>
        <p>{{ t('Para consultar el RAR de la operación y la respuesta HTTP, abre un paso de Vault.') }} <a href="/trazas">{{ t('Ver trazas') }}</a></p>
      </template>
      <template v-else-if="identity">
        <p v-if="identity.message" class="notice">{{ t(identity.message) }}</p>
        <p v-else-if="!identity.policies.length" class="notice">{{ t(panel.empty) }}</p>
        <article v-for="policy in identity.policies" :key="policy.name" class="policy">
          <header class="row"><strong class="mono">{{ policy.name }}</strong><span v-if="policy.source" class="small muted">{{ t(policy.source) }}</span></header>
          <pre v-if="policy.available" class="hcl">{{ policy.hcl }}</pre>
          <p v-else class="small muted">{{ t('El contenido HCL de esta política no está disponible.') }}</p>
        </article>
        <small v-if="verified" class="muted">{{ t('Consulta del inventario · {date}', {date: verified}) }}</small>
      </template>
      <p v-else-if="state === 'anonimo'" class="small"><a href="/auth/login">{{ t('Entra con Verify para ver los nombres y el HCL asociados a tu sesión.') }}</a></p>
      <p v-else-if="state === 'cargando'" class="small muted">{{ t('Consultando las políticas…') }}</p>
      <button v-else class="btn btn-sm" type="button" @click="load(true)">{{ t('Volver a consultar las políticas') }}</button>
      <form method="dialog"><button class="btn btn-sm">{{ t('Cerrar') }}</button></form>
    </Modal>
  </section>
</template>

<style scoped>
.identities { display: grid; min-width: 0; gap: var(--space-3); padding: var(--space-4); background: var(--c-surface); border-radius: var(--radius-md); scroll-margin-top: var(--space-4); }
.identities h2 { font-size: var(--type-scale-base); }
.who { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--space-1); }
.identity { display: flex; align-items: center; gap: var(--space-3); width: 100%; padding: var(--space-2); border: 0; border-radius: var(--radius-sm); text-align: left; cursor: pointer; background: transparent; color: var(--c-text); }
.identity:hover, .identity:focus-visible { background: var(--c-surface-2); }
.text { display: grid; min-width: 0; flex: 1; }
.swatch { flex: none; width: .65rem; height: .65rem; border-radius: 50%; background: var(--layer); }
.is-human { --layer: var(--layer-human); }
.is-ceiling { --layer: var(--layer-ceiling); }
.is-rar { --layer: var(--layer-rar); }
.is-agent .swatch { background: transparent; box-shadow: inset 0 0 0 1.5px var(--c-text-3); }
.chev { color: var(--c-text-3); }
.policy { display: grid; gap: var(--space-2); padding-top: var(--space-3); border-top: 1px solid var(--c-border); min-width: 0; }
.hcl { margin: 0; padding: var(--space-3); max-height: 16rem; overflow: auto; border-radius: var(--radius-sm); background: var(--c-surface-2); font: var(--type-scale-xs)/1.5 var(--font-mono), monospace; white-space: pre; }
.rar-routes { display: grid; gap: var(--space-2); padding-inline-start: var(--space-4); }
.rar-routes code, .policy header { overflow-wrap: anywhere; }
</style>
