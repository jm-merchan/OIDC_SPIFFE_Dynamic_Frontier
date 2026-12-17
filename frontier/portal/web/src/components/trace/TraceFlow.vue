<script setup lang="ts">
// El recorrido conserva las flechas, carriles y detalle del visor de trazas de Lumen.
import { t } from "../../lib/i18n";
import { computed, nextTick, onMounted, ref, watch } from "vue";
import ServiceIcon from "../ServiceIcon.vue";
import PermissionLayers from "./PermissionLayers.vue";
import VaultDecisionDialog from "./VaultDecisionDialog.vue";
import TraceTargetMenu from "./TraceTargetMenu.vue";
import TraceEvidence from "./TraceEvidence.vue";
import { labIdentity, callStatus, destinations, duration, type Call, type Trace } from "./types";

const props = defineProps<{ trace: Trace }>();
const filter = ref("");
const returns = ref(true);
const selectedId = ref("");
const decisionId = ref("");
const routeError = ref("");
const replay = ref(0);
const diagram = ref<HTMLElement>();
const inspectButton = ref<HTMLAnchorElement>();
const evidenceButton = ref<HTMLButtonElement>();
const evidencePanel = ref<InstanceType<typeof TraceEvidence>>();
const openEvidence = ref(false);
const targets = computed(() => destinations(props.trace));
const calls = computed(() => props.trace.calls.map((call, index) => ({ call, number: index + 1 }))
  .filter(({ call }) => !filter.value || call.target === filter.value));
const position = computed(() => Math.max(0, calls.value.findIndex(({ call }) => call.id === selectedId.value)));
const selected = computed(() => calls.value[position.value]);
watch(() => selected.value?.call.id, () => { openEvidence.value = false; });
function closeEvidence() {
  openEvidence.value = false;
  nextTick(() => evidenceButton.value?.focus());
}
function hasDecision(call?: Call) {
  return !!call && call.target === "vault" && !call.active && !!call.layers && (call.layer_mode === "obo" || call.layer_mode === "agent");
}
const rarTokenRequest = computed(() => props.trace.operation === t("Parámetros RAR")
  && selected.value?.call.target === "verify" && selected.value.call.detail === "POST /oauth2/token");

function name(id: string) { return props.trace.actors.find(a => a.id === id)?.name || id; }
function x(id: string) {
  const i = props.trace.actors.findIndex(a => a.id === id);
  return (i + 0.5) * 100 / props.trace.actors.length;
}
function delay(index: number) {
  return index * Math.min(.3, 5 / Math.max(1, calls.value.length)) + "s";
}
function choose(call: Call, scroll = false) {
  selectedId.value = call.id;
  if (scroll) nextTick(() => diagram.value?.querySelector('[aria-pressed="true"]')?.scrollIntoView({block: "nearest", inline: "nearest"}));
}
async function move(step: number, focus = false) {
  const entry = calls.value[position.value + step];
  if (!entry) return;
  choose(entry.call, true);
  if (focus) {
    await nextTick();
    diagram.value?.querySelector<HTMLButtonElement>('[aria-pressed="true"]')?.focus({preventScroll: true});
  }
}
function changeFilter(id: string) {
  filter.value = id;
  selectedId.value = calls.value[0]?.call.id || "";
}
function openDecision(call: Call) {
  if (filter.value && filter.value !== call.target) filter.value = "";
  choose(call, true);
  decisionId.value = call.id;
  const url = new URL(location.href);
  url.searchParams.set("paso", call.id);
  history.replaceState(null, "", url);
}
function followDecision(event: MouseEvent, call: Call) {
  if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return;
  event.preventDefault();
  openDecision(call);
}
async function closeDecision(openAudit = false) {
  const step = decisionId.value;
  decisionId.value = "";
  const url = new URL(location.href);
  url.searchParams.delete("paso");
  history.replaceState(null, "", url);
  if (openAudit && selected.value?.call.id === step && selected.value.call.has_evidence) {
    openEvidence.value = true;
    await nextTick();
    evidencePanel.value?.openAudit();
  } else {
    nextTick(() => inspectButton.value?.focus({preventScroll: true}));
  }
}
onMounted(async () => {
  const params = new URLSearchParams(location.search);
  const id = params.get("paso");
  if (id) {
    const call = props.trace.calls.find(c => c.id === id && hasDecision(c));
    if (call) openDecision(call);
    else routeError.value = t("El paso de Vault solicitado no está disponible en esta traza.");
  } else if (params.has("llamada")) {
    const call = props.trace.calls.find(c => c.id === params.get("llamada"));
    if (call) {
      choose(call, true);
      if (params.get("auditoria") === "1" && call.target === "vault" && call.has_evidence) {
        await nextTick();
        openEvidence.value = true;
        await nextTick();
        evidencePanel.value?.openAudit();
      }
    }
    else routeError.value = t("La llamada seleccionada no está disponible en esta traza.");
  }
});
</script>

<template>
  <section class="tf" aria-labelledby="trace-flow-title">
    <h2 id="trace-flow-title" class="tf-eyebrow">{{ t('RECORRIDO DE ESTA EJECUCIÓN') }}</h2>
    <p class="tf-intro">{{ t(trace.actors.some(actor => actor.id === 'reader')
      ? 'El lector usa un JWT de Verify. Selecciona una llamada para ver si actúa con una persona o con su propia identidad.'
      : trace.actors.some(actor => actor.id === 'operator')
        ? 'El agente usa su JWT de Verify. El operador usa AppRole para las tareas de administración en Vault. Selecciona una flecha para inspeccionar la llamada.'
        : 'Selecciona una flecha para ver quién hizo la llamada, qué servicio la recibió y cómo respondió.') }}</p>
    <p v-if="routeError" class="notice notice-warn" role="status">{{ routeError }}</p>
    <figure class="diagram tf-figure anim play">
      <div class="tf-toolbar">
        <TraceTargetMenu :actors="targets" :model-value="filter" @update:model-value="changeFilter"/>
        <label class="tf-switch"><input v-model="returns" type="checkbox" role="switch"> {{ t('Mostrar retorno') }}</label>
        <span class="tf-legend" aria-hidden="true"><span class="tf-key">{{ t('Petición') }}</span><span v-if="returns" class="tf-key is-reply">{{ t('Retorno registrado') }}</span></span>
        <button v-if="calls.length" class="btn btn-sm tf-replay" type="button" @click="replay++">{{ t('Repetir') }}</button>
      </div>
      <p v-if="!trace.calls.length" class="muted">{{ t(trace.busy ? 'Esperando la primera llamada…' : 'Esta operación terminó sin llamadas externas.') }}</p>
      <div v-else class="tf-layout">
        <div ref="diagram" class="tf-diagram" tabindex="0" :aria-label="t('Diagrama de secuencia con desplazamiento horizontal')">
          <div class="tf-canvas" :style="{minWidth: Math.max(480, trace.actors.length * 152) + 'px'}">
            <div class="tf-lifelines" aria-hidden="true"><i v-for="a in trace.actors" :key="a.id" :style="{left: x(a.id) + '%'}"></i></div>
            <div class="tf-actors" :style="{gridTemplateColumns: 'repeat(' + trace.actors.length + ', 1fr)'}">
              <div v-for="a in trace.actors" :key="a.id" class="tf-actor"
                   :class="{'tf-actor-active': a.id === selected?.call.source || a.id === selected?.call.target}">
                <span class="tf-actor-pill"><ServiceIcon :service="a.id" :size="20"/>{{ a.name }}</span>
              </div>
            </div>
            <button v-for="({ call, number }, index) in calls" :key="replay + call.id" type="button" class="tf-call"
                    :class="{'tf-selected': selected?.call.id === call.id, 'tf-failed': call.state === 'error'}"
                    :style="{'--d': delay(index), '--source': x(call.source) + '%', '--target': x(call.target) + '%'}"
                    :aria-pressed="selected?.call.id === call.id" :data-http="call.http_status"
                    :aria-label="t('Paso {step}. {source} a {target}. {title}. {status}', {step: number, source: name(call.source), target: name(call.target), title: t(call.title), status: callStatus(call)})"
                    @click="choose(call)" @focus="selectedId = call.id"
                    @keydown.down.prevent="move(1, true)" @keydown.up.prevent="move(-1, true)">
              <span class="tf-dot"></span><span class="tf-line"></span>
              <svg class="tf-head" viewBox="0 0 10 10" aria-hidden="true"><path d="M0 0 10 5 0 10Z"/></svg>
              <template v-if="returns && call.response_recorded">
                <span class="tf-line is-reply"></span>
                <svg class="tf-head is-reply" viewBox="0 0 10 10" aria-hidden="true"><path d="M10 0 0 5 10 10Z"/></svg>
              </template>
              <span class="tf-number">{{ number }}</span>
              <span class="tf-call-label"><strong>{{ t(call.title) }} <span class="tf-to">→ <ServiceIcon :service="call.target" :size="15"/> {{ name(call.target) }}</span></strong>
                <small>{{ t(call.detail) }}</small></span>
              <span class="tf-call-result">{{ callStatus(call) }} · {{ duration(call.duration_ms) }}</span>
            </button>
          </div>
        </div>
        <aside v-if="selected" class="tf-detail" :aria-label="t('Detalle de la llamada')">
          <div class="tf-step-nav"><span>{{ t('PASO {step} DE {total}', {step: selected.number, total: trace.calls.length}) }}</span>
            <div><button type="button" :aria-label="t('Llamada anterior')" :disabled="position <= 0" @click="move(-1)">←</button>
              <button type="button" :aria-label="t('Llamada siguiente')" :disabled="position >= calls.length - 1" @click="move(1)">→</button></div></div>
          <div class="tf-route"><span class="tf-route-actor"><ServiceIcon :service="selected.call.source"/>{{ name(selected.call.source) }}</span>
            <span class="tf-route-arrow">→</span>
            <span class="tf-route-actor"><ServiceIcon :service="selected.call.target"/>{{ name(selected.call.target) }}</span></div>
          <h3 aria-live="polite">{{ t(selected.call.title) }}</h3>
          <span class="tf-status http-code" :data-http="selected.call.http_status" :class="{'tf-error-status': selected.call.state === 'error'}">{{ callStatus(selected.call) }}</span>
          <p v-if="selected.call.step_kind === 'Inferencia' && selected.call.has_evidence" class="tf-decision">
            <button ref="evidenceButton" type="button" class="btn btn-sm" :aria-expanded="openEvidence"
              @click="openEvidence = !openEvidence">{{ t(openEvidence ? 'Ocultar evidencia' : 'Mensajes del LLM') }}</button>
          </p>
          <dl><template v-if="labIdentity(selected.call)"><dt>{{ t('Identidad que presenta la credencial') }}</dt><dd class="break">{{ labIdentity(selected.call) }}</dd></template>
            <template v-if="selected.call.phase">
              <dt>{{ t('Fase') }}</dt><dd>{{ selected.call.phase === 'classifier' ? t('Clasificador') : selected.call.phase === 'agent' ? 'Deep Agent' : selected.call.phase }}</dd>
              <template v-for="(value,key) in {
                'Agente': selected.call.agent_name, 'Verify · client ID (SHA-256)': selected.call.client_id_hash,
                'Vault · entity ID': selected.call.entity_id, 'Vault · issuer': selected.call.issuer_path,
                'sub': selected.call.subject, 'jti · SHA-256': selected.call.jti_hash,
                'IdP / rule ID': selected.call.federation_rule, 'Service account': selected.call.service_account,
                'Scope': selected.call.scope, 'API key ID': selected.call.api_key_id,
                'Lease · SHA-256': selected.call.lease_hash, 'TTL (s)':selected.call.ttl,
                'Vault · request ID': selected.call.request_id, 'API · request ID': selected.call.provider_request_id,
                'Credencial emitida en la traza': selected.call.issued_trace,
                'SHA-256 · 16': selected.call.token_hash, 'Input tokens':selected.call.input_tokens, 'Output tokens':selected.call.output_tokens
              }" :key="key"><template v-if="value != null"><dt>{{ t(key) }}</dt><dd class="break"><code>{{ value }}</code></dd></template></template>
            </template>
            <dt>{{ t('Operación') }}</dt><dd class="tf-endpoint">{{ t(selected.call.detail) }}</dd>
            <template v-if="selected.call.expected_http"><dt>{{ t('HTTP esperado') }}</dt><dd class="http-code" :data-http="selected.call.expected_http">{{ selected.call.expected_http }}</dd></template>
          </dl>
          <p v-if="rarTokenRequest" class="small">{{ t('El mismo agente pide un JWT a Verify por cada variante del RAR. El primero sirve de control. El segundo exige key_version. El tercero solo admite la versión 1 y el cuarto prohíbe batch_input.') }}</p>
          <div class="tf-times"><div><span>{{ t('Inicio en la traza') }}</span><strong>+{{ duration(selected.call.offset_ms) }}</strong></div>
            <div><span>{{ t('Duración') }}</span><strong>{{ duration(selected.call.duration_ms) }}</strong></div></div>
          <PermissionLayers v-if="selected.call.target === 'vault' && selected.call.layers && selected.call.layer_mode !== 'native'" class="tf-layers" plain
            :layers="{mode:selected.call.layer_mode || 'obo', layers:selected.call.layers}" :http-status="selected.call.http_status"/>
          <p v-if="hasDecision(selected.call)" class="tf-decision">
            <a ref="inspectButton" :href="'/trazas?id=' + trace.traceId + '&paso=' + selected.call.id" class="btn btn-sm" aria-haspopup="dialog" @click="followDecision($event, selected.call)">{{ t('Cómo decide Vault') }}</a>
          </p>
          <p v-if="selected.call.has_evidence && selected.call.step_kind !== 'Inferencia'" class="tf-decision">
            <button ref="evidenceButton" type="button" class="btn btn-sm" :aria-expanded="openEvidence"
                    @click="openEvidence = !openEvidence">{{ t(openEvidence ? 'Ocultar evidencia' : 'Inspeccionar evidencia') }}</button>
          </p>
        </aside>
      </div>
    </figure>
    <TraceEvidence v-if="openEvidence && selected?.call.has_evidence" ref="evidencePanel" :key="selected.call.id"
      :trace-id="trace.traceId" :call="selected.call" :step="selected.number" @close="closeEvidence"/>
    <VaultDecisionDialog v-if="decisionId" :key="decisionId" :trace="trace" :step-id="decisionId"
      :has-evidence="!!selected?.call.has_evidence" @close="closeDecision"/>
  </section>
</template>

<style scoped>
.tf{padding:var(--space-6);background:var(--c-surface);border: 1px solid transparent;border-radius:var(--radius-card);color:var(--c-text);font-size:var(--type-scale-sm)}
.tf h2.tf-eyebrow{font-size:var(--type-scale-xs);font-weight:600;letter-spacing:.14em;color:var(--c-text-2);margin:0;line-height:1.3}
.tf h3{font-size:var(--type-scale-lg);line-height:1.35;margin:10px 0 16px;font-weight:600}
.tf-intro{margin:12px 0 22px;color:var(--c-text-2);max-width:900px;line-height:1.7}
/* Filter bar of the diagram: one contained strip with a pill select, a switch and the key of the two arrow kinds. */
.tf-toolbar{display:flex;align-items:center;gap:var(--space-3) var(--space-6);flex-wrap:wrap;margin-bottom:var(--space-4);padding:var(--space-2) var(--space-2) var(--space-2) var(--space-4);border: 1px solid transparent;border-radius:var(--radius-md);background:var(--c-bg)}
.tf-switch{display:inline-flex;align-items:center;gap:var(--space-2);font-size:var(--type-scale-xs);color:var(--c-text-2);cursor:pointer;user-select:none}
.tf-switch input{appearance:none;-webkit-appearance:none;position:relative;flex:none;width:2.25rem;height:1.25rem;margin:0;border: 1px solid transparent;border-radius:var(--radius-pill);background:var(--c-surface-2);cursor:pointer;transition:background var(--motion-fast) var(--motion-ease),border-color var(--motion-fast) var(--motion-ease)}
.tf-switch input::after{content:"";position:absolute;top:50%;left:.15rem;width:.85rem;height:.85rem;margin-top:-.425rem;border-radius:50%;background:var(--c-text-3);transition:transform var(--motion-fast) var(--motion-ease),background var(--motion-fast) var(--motion-ease)}
.tf-switch input:checked{background:var(--color-accent);border-color:var(--color-accent)}
.tf-switch input:checked::after{transform:translateX(1rem);background:var(--color-accent-ink)}
.tf-switch:has(input:checked){color:var(--c-text)}
.tf input{accent-color:var(--color-accent-strong)}
.tf-legend{margin-left:auto;color:var(--c-text-2);font-size:var(--type-scale-xs);display:flex;gap:var(--space-4);flex-wrap:wrap}
.tf-key{display:inline-flex;align-items:center;gap:var(--space-2)}
.tf-key::before{content:"";width:1.5rem;border-top:1.5px solid var(--c-text)}
.tf-key.is-reply::before{border-top:1.5px dashed var(--c-text-3)}
.tf-actors{display:grid;position:sticky;top:0;z-index:2;background:var(--c-surface);padding:18px 0 14px;border-bottom:1px solid var(--c-border)}
.tf-detail{padding:22px;background:var(--c-bg);border-left:1px solid var(--c-border);min-height:100%;overflow-wrap:anywhere}
.tf-step-nav{display:flex;align-items:center;justify-content:space-between;font-size:var(--type-scale-xs);letter-spacing:.1em;color:var(--c-text-2);margin-bottom:20px}
.tf-step-nav div{display:flex;gap:6px}
.tf-step-nav button{height:30px;width:32px;background:var(--c-surface);border: 1px solid transparent;border-radius:8px;color:var(--c-text);font-size:var(--type-scale-base);cursor:pointer}
.tf-step-nav button:disabled{opacity:.3;cursor:default}
.tf-route{font-size:var(--type-scale-xs);font-weight:600}
.tf-route-arrow{color:var(--c-text-2)}
.tf-status{display:inline-block;font-size:var(--type-scale-xs);border: 1px solid transparent;border-radius:6px;padding:4px 8px;background:var(--c-surface)}
.tf-error-status{color:var(--color-danger);border-color:currentColor}
.tf dl{margin:20px 0}
.tf dt{font-size:var(--type-scale-xs);color:var(--c-text-2);margin-top:18px;margin-bottom:5px;text-transform:uppercase;letter-spacing:.07em}
.tf dd{font-size:var(--type-scale-xs);line-height:1.6;margin:0}
.tf-endpoint{font-family:var(--font-mono),ui-monospace,monospace}
.tf-times{display:grid;grid-template-columns:1fr 1fr;gap:12px;border-top:1px solid var(--c-border);padding-top:16px;margin-top:18px}
.tf-times div{display:grid;gap:6px}
.tf-times span{font-size:var(--type-scale-xs);color:var(--c-text-2)}
.tf-times strong{font-size:var(--type-scale-sm);font-weight:500}
.tf-note,.tf-notice{font-size:var(--type-scale-xs);line-height:1.65;padding:12px;background:var(--c-surface-2);border-radius:8px;margin:14px 0}
.tf-footer span:first-child{flex-shrink:0;font-weight:600}
.tf-layout{display:grid;grid-template-columns:minmax(0,1fr) 340px;border-radius:var(--radius-md);overflow:hidden;align-items:start;background:var(--c-bg)}
.tf-diagram{overflow:auto;max-height:820px;scrollbar-width:thin}
.tf-canvas{position:relative}
.tf-lifelines{position:absolute;inset:0;pointer-events:none}
.tf-lifelines i{position:absolute;top:0;bottom:0;width:1.5px;margin-left:-.75px;background:var(--c-border)}
.tf-actors{display:grid;position:sticky;top:0;z-index:2;background:var(--c-bg);padding:var(--space-4) 0 var(--space-3)}
.tf-actor{display:flex;align-items:center;flex-direction:column;gap:var(--space-1);text-align:center;padding:0 var(--space-2)}
.tf-actor-active .tf-actor-pill{box-shadow:inset 0 0 0 1.5px currentColor}
.tf-actor-pill{display:inline-flex;align-items:center;gap:var(--space-2);white-space:nowrap;padding:.4rem .9rem;border-radius:var(--radius-pill);background:var(--c-surface);font-weight:var(--type-weight-ui);font-variation-settings:"ROND" var(--roundness-ui)}
.tf-actor small{font-size:var(--type-scale-xs);color:var(--c-text-2);line-height:1.4}
.tf-call{display:block;position:relative;width:100%;height:118px;background:transparent;border:0;padding:0;cursor:pointer;color:var(--c-text);text-align:left;font:inherit;border-radius:var(--radius-md)}
.tf-call:hover{background:color-mix(in srgb,var(--c-surface) 70%,transparent)}
.tf-call.tf-selected{background:var(--c-surface)}
.tf-number{position:absolute;left:var(--space-3);top:44px;background:var(--c-text);color:var(--c-bg);border-radius:50%;width:26px;height:26px;display:grid;place-items:center;font-family:var(--font-mono),ui-monospace,monospace;font-size:var(--type-scale-xs);font-weight:700;z-index:1}
.tf-call-label{position:absolute;top:10px;right:var(--space-4);padding-left:14px;pointer-events:none;display:grid;gap:2px}
.tf-call-label strong{font-weight:var(--type-weight-ui);font-variation-settings:"ROND" var(--roundness-ui);overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
.tf-call-label small{font-family:var(--font-mono),ui-monospace,monospace;font-size:var(--type-scale-xs);color:var(--c-text-2);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.tf-to{font-weight:var(--type-weight-text);color:var(--c-text-2)}
.tf-call-result{position:absolute;top:90px;padding-left:14px;font-family:var(--font-mono),ui-monospace,monospace;font-size:var(--type-scale-xs);color:var(--c-text-2)}
.tf-line{position:absolute;height:0;border-top:1.5px solid var(--c-text);transform-origin:left center}
.tf-line.is-reply{border-top:1.5px dashed var(--c-text-3);transform-origin:right center}
.diagram .tf-call svg.tf-head{position:absolute;display:block;width:10px;height:10px;min-width:0;margin:-5px 0 0 -10px;fill:var(--c-text)}
.diagram .tf-call svg.tf-head.is-reply{margin-left:0;fill:var(--c-text-3)}
.tf-dot{position:absolute;width:8px;height:8px;margin:-4px 0 0 -4px;border-radius:50%;background:var(--c-text)}
.tf-failed .tf-line{border-top-color:var(--color-danger)}
.diagram .tf-call.tf-failed svg.tf-head{fill:var(--color-danger)}
.tf-failed .tf-dot,.tf-failed .tf-number{background:var(--color-danger)}
.tf-failed .tf-call-result{color:var(--color-danger)}
.tf-error-status{color:var(--color-danger);border-color:currentColor}
.tf-replay{margin-left:0}
.tf-route{display:flex;align-items:center;flex-wrap:wrap;gap:var(--space-2);font-weight:var(--type-weight-ui)}
.tf-route-actor{display:inline-flex;align-items:center;gap:6px}
.tf-layers{margin:var(--space-4) 0}
/* Step by step. Without `anim` (no JavaScript animation, reduced motion) everything is simply visible. */
.diagram.anim .tf-call .tf-line,.diagram.anim .tf-call .tf-head,.diagram.anim .tf-call .tf-dot{opacity:0}
.diagram.anim.play .tf-call .tf-dot{animation:dg-in var(--motion-fast) var(--motion-ease) var(--d,0s) both}
.diagram.anim.play .tf-call .tf-line{animation:tf-draw 450ms var(--motion-ease) var(--d,0s) both}
.diagram.anim.play .tf-call .tf-head{animation:dg-in var(--motion-fast) var(--motion-ease) calc(var(--d,0s) + 380ms) both}
.diagram.anim.play .tf-call .tf-line.is-reply{animation-delay:calc(var(--d,0s) + 450ms)}
.diagram.anim.play .tf-call .tf-head.is-reply{animation-delay:calc(var(--d,0s) + 830ms)}
/* Selecting a step traces its arrows again. */
.diagram.anim.play .tf-call.tf-redraw .tf-line{animation:tf-draw 450ms var(--motion-ease) both}
.diagram.anim.play .tf-call.tf-redraw .tf-line.is-reply{animation-delay:450ms}
.diagram.anim.play .tf-call.tf-redraw .tf-head{animation:dg-in var(--motion-fast) var(--motion-ease) 380ms both}
.diagram.anim.play .tf-call.tf-redraw .tf-head.is-reply{animation-delay:830ms}
.diagram.anim.play .tf-call.tf-redraw .tf-dot{animation:none;opacity:1}
@keyframes tf-draw{from{opacity:1;transform:scaleX(0)}to{opacity:1;transform:scaleX(1)}}
@media (prefers-reduced-motion:reduce){.diagram.anim .tf-call .tf-line,.diagram.anim .tf-call .tf-head,.diagram.anim .tf-call .tf-dot{opacity:1;animation:none!important}}
@media (max-width:900px){.tf-layout{grid-template-columns:1fr}.tf-diagram{max-height:480px}}
@keyframes dg-in { from { opacity: 0; } to { opacity: 1; } }
.tf-call-label, .tf-call-result { left: var(--source); }
.tf-dot { top: 62px; left: var(--source); }
.tf-line { top: 62px; left: var(--source); width: calc(var(--target) - var(--source)); }
.tf-head { top: 62px; left: var(--target); }
.tf-line.is-reply, .tf-head.is-reply { top: 82px; }
.tf-head.is-reply { left: var(--source); }
.tf-detail { min-width: 0; }
.tf-call:is([data-http="200"],[data-http="403"]) .tf-call-result, .tf-status[data-http="403"] { color: var(--http-ink); }
.tf-call:is([data-http="200"],[data-http="403"]) .tf-line.is-reply, .tf-call[data-http="403"] .tf-line { border-color: var(--http-mark); }
.diagram .tf-call:is([data-http="200"],[data-http="403"]) svg.tf-head.is-reply, .diagram .tf-call[data-http="403"] svg.tf-head { fill: var(--http-mark); }
.tf-call[data-http="403"] :is(.tf-dot,.tf-number) { background:var(--http-mark); }
.tf-call[data-http="403"] .tf-number { color:#1e1b1a; }
.tf-decision { display: grid; justify-items: start; gap: var(--space-1); margin-top: var(--space-4); }
.tf { container-type: inline-size; }
@container (max-width: 56rem) {
  .tf-layout { grid-template-columns: minmax(0, 1fr); }
  .tf-diagram { max-height: 28rem; }
  .tf-detail { border-left: 0; border-top: 1px solid var(--c-border); }
}
@media (max-width: 600px) {
  .tf { padding: var(--space-4) var(--space-3); }
  .tf-legend { margin-left: 0; }
  .tf-detail { padding: var(--space-4); }
}
</style>
