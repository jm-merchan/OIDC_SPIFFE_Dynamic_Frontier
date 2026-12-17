<script setup lang="ts">
// The four permission layers of a Vault decision, drawn as overlapping lobes around the authorized actions.
// The layers that apply to this call are in colour; the ones that do not take part are greyed out.
// Data comes from app/trace_flow.py (permission_layers): it describes the controls Vault applies to the credential
// presented, not which layer granted or denied. The outcome shown in the centre is the HTTP status of the call.
import { computed } from "vue";
import { t } from "../../lib/i18n";
import { SERVICE_ICONS } from "../../lib/icons";

type State = "applied" | "unused" | "unknown";
interface Entry { type?: string; path?: string; capabilities?: string[]; [key: string]: unknown }
interface Layers {
  mode: "obo" | "agent" | "native" | "login" | "public";
  layers: Record<"human" | "ceiling" | "agent" | "rar", { state: State } | State>;
  authorization_details?: Entry[];
}
const props = defineProps<{
  layers: Layers; agentName?: string; httpStatus?: number | null; compact?: boolean;
  /** Only the labelled drawing: the caller supplies its own heading and rows. */
  plain?: boolean;
  /** Lobes become buttons: the caller shows the identity and policies behind the chosen layer. */
  selectable?: boolean; selected?: string;
}>();
const emit = defineEmits<{ select: [key: "human" | "ceiling" | "agent" | "rar"] }>();
const NAMES = { human: "Políticas humanas", ceiling: "Políticas techo", agent: "Políticas del agente", rar: "Authorization details" };
const lobe = (key: keyof typeof NAMES) => props.selectable
  ? { role: "button", tabindex: 0, "aria-label": t(NAMES[key]), "aria-pressed": props.selected === key,
      onClick: () => emit("select", key),
      onKeydown: (e: KeyboardEvent) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); emit("select", key); } } }
  : {};

const state = (key: keyof Layers["layers"]): State => {
  const value = props.layers.layers[key];
  const result = typeof value === "string" ? value : value?.state;
  return result === "applied" || result === "unused" ? result : "unknown";
};
const STATE_NAMES = { applied: "Interviene", unused: "No interviene", unknown: "Sin determinar" };
const anyApplied = computed(() => (["human", "ceiling", "agent", "rar"] as const).some((k) => state(k) === "applied"));
const outcome = computed(() => {
  const code = props.httpStatus;
  if (code === 403) return "denied";
  if (typeof code === "number" && code >= 200 && code < 300) return "allowed";
  return anyApplied.value ? "pending" : "none";
});
// Icon, two-line caption and (when the call has an outcome) its verdict are centred as one block in the circle.
const core = computed(() => props.httpStatus === undefined ? { icon: 147, text: 179 } : { icon: 140, text: 174 });
const OUTCOMES = { denied: "Denegado", allowed: "Permitido", pending: "Sin dictamen", none: "Sin dictamen" };
const MODES: Record<string, [string, string]> = {
  obo: ["Delegación OBO", "Política humana ∩ techo del agente ∩ authorization details"],
  agent: ["Agente autónomo", "Políticas del agente ∩ authorization details, si el token los lleva"],
  native: ["Token nativo de Vault", "Las capas de delegación no intervienen: deciden las políticas del token."],
  login: ["Autenticación en Vault", "Vault valida el método de autenticación antes de emitir una credencial."],
  public: ["Ruta pública", "No requiere token: ninguna capa interviene."],
};
const ROWS = [
  { key: "human" as const, title: "Políticas humanas", question: "¿Tiene acceso la persona?", note: "Políticas de la persona, implícitas en la delegación al agente" },
  { key: "ceiling" as const, title: "Políticas techo", question: "¿Está la acción dentro del límite de seguridad?", note: "Techo del agente: límite propio de la delegación" },
  { key: "agent" as const, title: "Políticas del agente", question: "¿Tiene acceso el agente?", note: "Políticas base del agente cuando actúa por sí mismo" },
  { key: "rar" as const, title: "Authorization details", question: "¿Pide el agente este acceso ahora?", note: "RAR: contexto de esta petición concreta" },
];
const detail = (key: string) => {
  if (state(key as any) !== "applied") return "";
  if ((key === "ceiling" || key === "agent") && props.agentName) return props.agentName;
  if (key === "rar") return (props.layers.authorization_details || []).map((e) => `${(e.capabilities || []).join(", ")} · ${e.path}`).join("\n");
  return "";
};
// Two-line labels are translated whole, so each language chooses its own line break.
const lines = (text: string) => t(text).split("|");
const label = computed(() => [t(MODES[props.layers.mode][0]), ...ROWS.map(r => t(r.title) + " · " + t(STATE_NAMES[state(r.key)])),
  ...(props.httpStatus === undefined ? [] : [t("Respuesta de Vault") + " · " + t(OUTCOMES[outcome.value])])].join(". "));
</script>

<template>
  <section class="pl" :class="{ 'pl-compact': compact }">
    <header v-if="!compact && !plain" class="pl-head">
      <span class="label">{{ t('PERMISOS QUE SE APLICAN') }}</span>
      <strong class="ui">{{ t(MODES[layers.mode][0]) }}</strong>
      <p class="small muted">{{ t(MODES[layers.mode][1]) }}</p>
    </header>
    <svg class="pl-figure" :class="{ 'pl-selectable': selectable }" viewBox="0 0 380 340" :role="selectable ? 'group' : 'img'" :aria-label="label">
      <g class="pl-lobe pl-human" :class="['is-' + state('human'), { 'is-selected': selected === 'human' }]" v-bind="lobe('human')">
        <rect x="8" y="118" width="244" height="104" rx="52" />
        <path class="pl-glyph" transform="translate(60 142)" d="M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm-7 9a7 7 0 0 1 14 0" />
        <text x="72" y="178" text-anchor="middle"><tspan v-for="(line, i) in lines('Políticas|humanas')" :key="i" x="72" :dy="i ? 14 : 0">{{ line }}</tspan></text>
      </g>
      <g class="pl-lobe pl-agent" :class="['is-' + state('agent'), { 'is-selected': selected === 'agent' }]" v-bind="lobe('agent')">
        <rect x="128" y="118" width="244" height="104" rx="52" />
        <path class="pl-glyph" transform="translate(296 142)" d="M12 3v3M6 8h12a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2Zm3 5v2m6-2v2" />
        <text x="308" y="178" text-anchor="middle"><tspan v-for="(line, i) in lines('Políticas|del agente')" :key="i" x="308" :dy="i ? 14 : 0">{{ line }}</tspan></text>
      </g>
      <g class="pl-lobe pl-ceiling" :class="['is-' + state('ceiling'), { 'is-selected': selected === 'ceiling' }]" v-bind="lobe('ceiling')">
        <rect x="138" y="6" width="104" height="226" rx="52" />
        <path class="pl-glyph" transform="translate(178 26)" d="M12 3 5 6v6c0 4.5 3 7.5 7 9 4-1.5 7-4.500 7-9V6l-7-3Zm-3 9 2 2 4-4" />
        <text x="190" y="66" text-anchor="middle"><tspan v-for="(line, i) in lines('Políticas|techo')" :key="i" x="190" :dy="i ? 14 : 0">{{ line }}</tspan></text>
      </g>
      <g class="pl-lobe pl-rar" :class="['is-' + state('rar'), { 'is-selected': selected === 'rar' }]" v-bind="lobe('rar')">
        <rect x="138" y="108" width="104" height="226" rx="52" />
        <path class="pl-glyph" transform="translate(178 244)" d="M7 3h7l5 5v11a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Zm7 0v5h5M9 13h6m-6 4h6" />
        <text x="190" y="284" text-anchor="middle"><tspan x="190">Authorization</tspan><tspan x="190" dy="14">details</tspan></text>
      </g>
      <g class="pl-core" :class="'is-' + outcome">
        <circle cx="190" cy="170" r="50" />
        <image :href="SERVICE_ICONS.vault" x="180" :y="core.icon" width="20" height="20" :style="{ '--icon-cy': core.icon + 10 + 'px' }" />
        <text x="190" :y="core.text" text-anchor="middle"><tspan v-for="(line, i) in lines('Respuesta|de Vault')" :key="i" x="190" :dy="i ? 13 : 0">{{ line }}</tspan></text>
        <text v-if="httpStatus !== undefined" class="pl-outcome" x="190" y="201" text-anchor="middle">{{ t(OUTCOMES[outcome]) }}</text>
      </g>
    </svg>
    <ul v-if="!compact && !plain" class="pl-rows">
      <li v-for="row in ROWS" :key="row.key" :class="['pl-row', 'pl-' + row.key, 'is-' + state(row.key)]">
        <span class="pl-swatch" aria-hidden="true"></span>
        <div>
          <strong>{{ t(row.question) }}</strong>
          <span class="small muted">{{ t(row.note) }}</span>
          <code v-if="detail(row.key)" class="pl-detail">{{ detail(row.key) }}</code>
        </div>
        <span class="pill" :class="{ 'pl-on': state(row.key) === 'applied' }">{{ t(STATE_NAMES[state(row.key)]) }}</span>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.pl { display: grid; gap: var(--space-3); }
.pl-head { display: grid; gap: 2px; }
.pl-figure { width: 100%; max-width: 380px; height: auto; justify-self: center; }
.pl-compact .pl-figure { max-width: 190px; }
/* Too small for text: the caller names the layers next to the figure. Shapes, colours and glyphs carry the state. */
.pl-compact text { display: none; }
.pl-compact .pl-glyph { stroke-width: 2.4; }
.pl-compact .pl-core image { transform: scale(2); transform-origin: 190px var(--icon-cy); transform-box: view-box; translate: 0 calc(170px - var(--icon-cy)); }
.pl-human { --layer: var(--layer-human); }
.pl-ceiling { --layer: var(--layer-ceiling); }
.pl-agent { --layer: var(--layer-agent); }
.pl-rar { --layer: var(--layer-rar); }
.pl-lobe rect { fill: color-mix(in srgb, var(--layer) 14%, transparent); stroke: var(--layer); stroke-width: 1.5; }
.pl-lobe text { font-family: var(--font-sans), system-ui, sans-serif; font-size: 12px; font-weight: var(--type-weight-ui); fill: var(--c-text); }
.pl-glyph { fill: none; stroke: var(--layer); stroke-width: 1.6; stroke-linecap: round; stroke-linejoin: round; }
/* A layer that does not take part: transparent and grey. */
.pl-lobe.is-unused rect { fill: transparent; stroke: var(--c-text-3); stroke-dasharray: 4 5; }
.pl-lobe.is-unused .pl-glyph { stroke: var(--c-text-3); }
.pl-lobe.is-unused text { fill: var(--c-text-2); }
.pl-lobe.is-unknown rect { fill: transparent; stroke: var(--c-text-2); stroke-dasharray: 2 3; }
.pl-lobe { transition: opacity var(--motion-base) var(--motion-ease); }
.pl-selectable .pl-lobe { cursor: pointer; outline: 0; }
.pl-selectable .pl-lobe:hover rect, .pl-selectable .pl-lobe:focus-visible rect, .pl-lobe.is-selected rect { stroke-width: 3.5; }
.pl-selectable .pl-lobe.is-unused:is(:hover, :focus-visible, .is-selected) rect { stroke: var(--c-text-2); }
.pl-core circle { fill: var(--c-surface); stroke: var(--c-text); stroke-width: 2; }
.pl-core text { font-family: var(--font-sans), system-ui, sans-serif; font-size: 10.5px; font-weight: var(--type-weight-ui); fill: var(--c-text); }
.pl-core.is-allowed circle { stroke: var(--color-ok); stroke-width: 3; }
.pl-core.is-denied circle { stroke: var(--color-danger); stroke-width: 3; }
.pl-core.is-none circle { stroke: var(--c-text-3); stroke-dasharray: 4 5; }
.pl-core .pl-outcome { font-family: var(--font-mono), ui-monospace, monospace; font-size: 9.5px; letter-spacing: var(--type-tracking-label); text-transform: uppercase; }
.pl-core.is-denied .pl-outcome { fill: var(--color-danger); }
.pl-core.is-allowed .pl-outcome { fill: var(--color-ok); }
.pl-rows { list-style: none; margin: 0; padding: 0; display: grid; gap: var(--space-2); }
.pl-row { display: grid; grid-template-columns: auto 1fr auto; gap: var(--space-3); align-items: start; padding: var(--space-2) 0; }
.pl-row > div { display: grid; gap: 2px; min-width: 0; }
.pl-row strong { font-weight: var(--type-weight-ui); font-size: var(--type-scale-xs); }
.pl-swatch { width: 12px; height: 12px; margin-top: 4px; border-radius: 50%; background: var(--layer); }
.pl-row .muted, .pl-row.is-unused { color: var(--c-text-2); }
.pl-row.is-unused .pl-swatch { background: transparent; box-shadow: inset 0 0 0 1.5px var(--c-text-3); }
.pl-detail { white-space: pre-wrap; overflow-wrap: anywhere; color: var(--c-text-2); }
.pl-on { border-color: var(--layer); color: var(--c-text); }
@media (prefers-reduced-motion: reduce) { .pl-lobe { transition: none; } }
</style>
