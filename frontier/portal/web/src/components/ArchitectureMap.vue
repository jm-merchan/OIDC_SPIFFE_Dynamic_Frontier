<script setup lang="ts">
import { t } from "../lib/i18n";
import { computed, onMounted, ref } from "vue";
import ArchitectureDiagram from "./ArchitectureDiagram.vue";
import ServiceIcon from "./ServiceIcon.vue";
import {routes, preview, show, models} from "../lib/frontier";
import { delegated, inference, operations, storage } from "../lib/serieArchitecture";
import "../styles/diagram.css";

const patterns = [
  { id: "obo", name: "Delegado (OBO)", summary: "Lumen solicita acceso a Vault en nombre de la persona que ha iniciado sesión." },
  { id: "llm", name: "Inferencia dinámica", summary: "Elige la identidad que usará el agente en la próxima consulta." },
  { id: "kmip", name: "Cifrado en reposo", summary: "MySQL Enterprise conecta su llavero con el motor KMIP de Vault." },
] as const;
type Pattern = typeof patterns[number]["id"];
const selected = ref<Pattern>("obo");
const operation = ref<keyof typeof operations>("catalogo");
const view = ref<"architecture" | "flow">("architecture");
const open = ref(true);
const preference = "lumen.serie.architecture";
onMounted(() => {
  try { open.value = localStorage.getItem(preference) !== "closed"; } catch { /* private mode */ }
});
function fold() {
  open.value = !open.value;
  try { localStorage.setItem(preference, open.value ? "open" : "closed"); } catch { /* private mode */ }
}
function move(event: KeyboardEvent, index: number) {
  const offset = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
  if (!offset) return;
  event.preventDefault();
  selected.value = patterns[(index + offset + patterns.length) % patterns.length].id;
  document.getElementById("arch-tab-" + selected.value)?.focus();
}
const graph = computed(() => selected.value === "obo" ? delegated(operation.value)
  : selected.value === "llm" ? inference(preview.value) : storage());
const title = computed(() => selected.value === "obo" ? operations[operation.value]
  : selected.value === "llm" ? preview.value.label + " · " + preview.value.method : "Claves de los tablespaces InnoDB");
const caption = computed(() => selected.value === "obo"
  ? "Vault comprueba los permisos de la persona, el techo del agente registrado y las rutas del RAR."
  : selected.value === "llm" ? "El clasificador usa su propia identidad. Solo las consultas admitidas pasan al agente. Si está configurado, LangSmith recibe la pregunta, la respuesta final y los metadatos del turno."
  : "InnoDB cifra las tablas. El llavero accede a KMIP cuando necesita material criptográfico.");
</script>

<template>
  <section id="arquitectura" class="arch" aria-labelledby="arch-title">
    <div class="arch-head">
      <div class="arch-title"><span class="label">{{ t('Arquitectura de la demo') }}</span><h2 id="arch-title" class="display">{{ t('Identidades y flujos de autorización') }}</h2></div>
      <button type="button" class="btn btn-ghost btn-sm" :aria-expanded="open" aria-controls="arch-body" @click="fold">
        {{ t(open ? "Ocultar diagrama" : "Ver diagrama") }}<span class="chevron" :class="{ up: open }" aria-hidden="true"></span>
      </button>
    </div>
    <div v-show="open" id="arch-body" class="arch-body">
      <div class="arch-pick">
        <div class="tabs" role="tablist" :aria-label="t('Patrón de arquitectura')">
          <button v-for="(pattern, index) in patterns" :key="pattern.id" class="tab" role="tab" type="button"
                  :id="'arch-tab-' + pattern.id" aria-controls="arch-panel" :aria-selected="selected === pattern.id"
                  :tabindex="selected === pattern.id ? 0 : -1" @click="selected = pattern.id" @keydown="move($event, index)">{{ t(pattern.name) }}</button>
        </div>
        <p class="small muted summary">{{ t(patterns.find(p => p.id === selected)!.summary) }}</p>
      </div>
      <div id="arch-panel" role="tabpanel" class="explorer" :aria-labelledby="'arch-tab-' + selected">
        <div v-if="selected === 'obo'" class="services" role="group" :aria-label="t('Operación delegada')">
          <button v-for="(label, id) in operations" :key="id" class="service" type="button" :aria-pressed="operation === id"
                  aria-controls="identity-projection" @click="operation = id">
            <ServiceIcon :service="id === 'guardar' || id === 'revelar' ? 'vault' : 'mysql'" :size="21"/>{{ t(label) }}
          </button>
        </div>
        <div v-if="selected === 'llm'" class="services" role="group" :aria-label="t('Inferencia dinámica')">
          <button v-for="r in routes" :key="r.id" class="service" type="button" :aria-pressed="preview.id === r.id" @click="show(r.id)">
            <ServiceIcon :service="r.id.split('-')[0]" :size="21"/>{{ r.label }} · {{ r.method.split(" · ")[0] }}
          </button>
        </div>
        <p v-if="selected === 'llm' && models && !models[preview.id]" class="small muted" role="status">{{ t("Solo vista previa. Falta configurar esta ruta. El chat conserva el LLM Provider activo.") }}</p>
        <ArchitectureDiagram id="identity-projection" v-model:view="view" :graph="graph" :title="t(title)"
                             :caption="t(caption)" :scenario="selected === 'obo' ? operation : selected + preview.id"/>
        <a v-if="selected === 'obo'" class="small" href="#quien-interviene">{{ t('Ver quién interviene en Vault y qué políticas se aplican') }}</a>
      </div>
    </div>
  </section>
</template>

<style scoped>
.arch {
  display: flex; flex-direction: column; gap: var(--space-4); padding: var(--space-4) var(--space-6);
  border: 1px solid transparent; border-radius: var(--radius-md); background: var(--c-surface);
}
.arch-head { display: flex; align-items: center; justify-content: space-between; gap: var(--space-4); flex-wrap: wrap; }
.arch-title { display: flex; flex-direction: column; gap: var(--space-1); min-width: 0; }
.arch-title h2 { font-size: var(--type-scale-lg); }
.chevron {
  width: 0.4rem; height: 0.4rem; border-right: 1.5px solid currentColor; border-bottom: 1.5px solid currentColor;
  transform: translateY(-25%) rotate(45deg); transition: transform var(--motion-fast) var(--motion-ease);
}
.chevron.up { transform: translateY(25%) rotate(-135deg); }
.arch-body, .arch-panel { display: flex; flex-direction: column; gap: var(--space-4); }
.arch-pick { display: flex; align-items: center; gap: var(--space-3) var(--space-6); flex-wrap: wrap; }
.tabs { display: inline-flex; flex-wrap: wrap; max-width: 100%; padding: var(--space-1); border-radius: var(--radius-pill); background: var(--c-surface-2); }
.tab {
  padding: var(--space-2) var(--space-4); border: 0; border-radius: var(--radius-pill); background: transparent; cursor: pointer;
  font-size: var(--type-scale-xs); font-weight: var(--type-weight-ui); font-variation-settings: "ROND" var(--roundness-ui);
  color: var(--c-text-2); line-height: var(--type-leading-snug); white-space: nowrap;
  transition: background var(--motion-fast) var(--motion-ease), color var(--motion-fast) var(--motion-ease);
}
.tab:hover { color: var(--c-text); }
.tab[aria-selected="true"] { background: var(--c-text); color: var(--c-bg); }
.summary { flex: 1 1 22rem; min-width: 0; }

@media (max-width: 600px) { .arch { padding: var(--space-4); } }
@media (prefers-reduced-motion: reduce) { .arch * { transition: none; } }
</style>
