<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref, useId } from 'vue';
import { t } from '../lib/i18n';
import { tip, type Diagram, type Point } from '../lib/architectureDiagram';
import ServiceIcon from './ServiceIcon.vue';

const props = defineProps<{ graph: Diagram; title: string; detail?: string; caption: string; scenario: string }>();
const view = defineModel<'architecture' | 'flow'>('view', { required: true });
const descriptionId = useId();
const revision = ref(0);
const actors = computed(() => props.graph.nodes);
const description = computed(() => props.graph.messages.map((msg, i) => {
  const name = (id: string) => actors.value.find(n => n.id === id)?.name;
  return [`${i+1}. ${name(msg.from)} → ${name(msg.to)}`, msg.text, msg.detail, msg.body].filter(Boolean).join('. ');
}).join('. '));
// Narrow screens cannot hold the drawing at a readable size: the same steps are listed instead.
const steps = computed(() => props.graph.messages.map(msg => ({ ...msg,
  fromName: actors.value.find(n => n.id === msg.from)?.name, toName: actors.value.find(n => n.id === msg.to)?.name })));
const frame = ref<HTMLElement>();
const availableWidth = ref(0);
let observer: ResizeObserver;
onMounted(() => {
  observer = new ResizeObserver(([entry]) => { availableWidth.value = Math.floor(entry.contentRect.width); });
  if (frame.value) observer.observe(frame.value);
});
onBeforeUnmount(() => observer?.disconnect());
// Add horizontal space between lifelines on wide screens without scaling text or row heights.
const longestLine = computed(() => Math.max(0, ...props.graph.messages.map(m =>
  Math.max(m.text.length, m.detail?.length ?? 0, m.body?.length ?? 0))));
const width = computed(() => Math.max(800, availableWidth.value, actors.value.length * 150,
  Math.ceil(longestLine.value * 7.1) + 52));
const lifeX = (id: string) => 76 + actors.value.findIndex(a => a.id === id) * (width.value-152)/(actors.value.length-1);
const rows = computed(() => {
  let bottom = 40;
  return props.graph.messages.map(msg => {
    const phaseY = bottom + 16;
    if (msg.phase) bottom += 28;
    const lines = [msg.text, msg.detail, msg.body].filter((s): s is string => !!s);
    const labelY = bottom + 17;
    const y = labelY + (lines.length-1)*15 + 8;
    const x = lifeX(msg.from), end = lifeX(msg.to);
    const points: Point[] = x === end ? [[x,y-3],[x+36,y-3],[x+36,y+6],[x,y+6]] : [[x,y],[end,y]];
    const longest = Math.max(...lines.map(s => s.length));
    const labelX = Math.max(16, Math.min(Math.min(x,end)+9, width.value-longest*7.1-49));
    bottom = y + (x === end ? 9 : 3);
    return { ...msg, phaseY, labelX, labelY, points, y, lines };
  });
});
const sequenceHeight = computed(() => (rows.value.at(-1)?.y ?? 40) + 17);
const key = computed(() => [props.scenario, view.value, revision.value].join('-'));
const pointsText = (points: Point[]) => points.map(p => p.join(',')).join(' ');
</script>

<template>
  <figure class="diagram anim play" :aria-label="title">
    <div class="controls">
      <h3 class="ui">{{ title }} <small v-if="detail">{{ detail }}</small></h3>
      <div class="views" role="group" :aria-label="t('Vista del diagrama')">
        <button type="button" :aria-pressed="view === 'architecture'" @click="view = 'architecture'">{{ t('Arquitectura') }}</button>
        <button type="button" :aria-pressed="view === 'flow'" @click="view = 'flow'">{{ t('Flujo') }}</button>
      </div>
      <button type="button" class="btn btn-sm replay" @click="revision++">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
          <path d="M4 10a8 8 0 1 1 1 7M4 4v6h6" />
        </svg>{{ t('Repetir') }}
      </button>
    </div>
    <div class="projection" :class="{ 'with-aside': $slots.aside }">
      <slot name="aside" />
      <div ref="frame" class="frame" tabindex="0" :aria-label="title">
        <svg v-if="view === 'architecture'" :key="'map-' + key" class="map" viewBox="0 0 990 377" role="img" :aria-label="t('Arquitectura') + ' · ' + title" :aria-describedby="descriptionId">
          <desc :id="descriptionId">{{ description }}</desc>
          <g v-for="(w,i) in graph.wires" :key="w.id" class="dg-step" :style="{ '--d': (i*0.22)+'s' }">
            <polyline class="dg-arrow is-draw" pathLength="1" :points="pointsText(w.points)" />
            <polygon class="dg-head" :points="tip(w.points)" />
            <text class="dg-mono dg-halo" :x="w.at[0]" :y="w.at[1]" :text-anchor="w.anchor">{{ w.label }}</text>
            <line v-if="w.credential" class="dg-life" :x1="w.badge[0]" :x2="w.badge[0]" :y1="w.badge[1]+11" y2="350" />
            <text v-if="w.credential" class="dg-mono dg-2" :x="w.at[0]" y="366" text-anchor="middle">{{ w.credential }}</text>
            <circle class="dg-num" :cx="w.badge[0]" :cy="w.badge[1]" r="10" />
            <text class="dg-num-ink" :x="w.badge[0]" :y="w.badge[1]+4" text-anchor="middle">{{ w.step }}</text>
          </g>
          <g v-for="n in graph.nodes" :key="n.id" :data-actor="n.id">
            <rect class="dg-box" :x="n.x-85" :y="n.y-47" width="170" height="94" rx="14" />
            <foreignObject :x="n.x-14" :y="n.y-36" width="28" height="28"><ServiceIcon :service="n.icon" :size="28" /></foreignObject>
            <text class="dg-ui" :x="n.x" :y="n.y+13" text-anchor="middle">{{ n.name }}</text>
            <text class="dg-mono dg-2 sub" :x="n.x" :y="n.y+33" text-anchor="middle">{{ n.sub }}</text>
          </g>
        </svg>
        <svg v-else :key="'flow-' + key" class="sequence" :style="{ width: width+'px' }" :viewBox="'0 0 '+width+' '+sequenceHeight" role="img" :aria-label="t('Flujo')+' · '+title" :aria-describedby="descriptionId">
          <desc :id="descriptionId">{{ description }}</desc>
          <g v-for="a in actors" :key="a.id" :data-actor="a.id">
            <line class="dg-life" :x1="lifeX(a.id)" :x2="lifeX(a.id)" y1="38" :y2="sequenceHeight-4" />
            <!-- An HTML pill, so that icon and name are centred together whatever the name's length. -->
            <foreignObject :x="lifeX(a.id)-76" y="4" width="152" height="36">
              <div class="actor-head"><span class="actor-pill"><ServiceIcon :service="a.icon" :size="18" />{{ a.name }}</span></div>
            </foreignObject>
          </g>
          <g v-for="(msg,i) in rows" :key="i" class="dg-step" :data-http="msg.expectedHttp" :style="{ '--d': (i*0.40)+'s', '--dg-draw': '400ms' }">
            <g v-if="msg.phase">
              <line class="dg-life" x1="24" :x2="width-24" :y1="msg.phaseY" :y2="msg.phaseY" />
              <rect class="dg-box" x="24" :y="msg.phaseY-10" :width="msg.phase.length*7+24" height="20" rx="10" />
              <text class="dg-ui" x="36" :y="msg.phaseY+4">{{ msg.phase }}</text>
            </g>
            <polyline :class="['dg-arrow', msg.reply ? 'is-reply' : 'is-draw']" :pathLength="msg.reply ? undefined : 1" :points="pointsText(msg.points)" />
            <polygon :class="['dg-head', { 'is-reply': msg.reply }]" :points="tip(msg.points)" />
            <!-- Same numbered badge as the architecture view and the trace: one step, one number, everywhere. -->
            <circle class="dg-num" :cx="msg.labelX+8" :cy="msg.labelY-4" r="8" />
            <text class="dg-num-ink step" :x="msg.labelX+8" :y="msg.labelY-0.5" text-anchor="middle">{{ i+1 }}</text>
            <text v-for="(line,j) in msg.lines" :key="j" class="dg-mono dg-halo" :class="{ 'dg-2': j > 0, 'http-code': msg.expectedHttp && j === 1, payload: msg.body && j === msg.lines.length-1 }"
                  :x="msg.labelX+22" :y="msg.labelY+j*15">{{ line }}</text>
          </g>
        </svg>
      </div>
    </div>
    <ol class="steps">
      <li v-for="(msg,i) in steps" :key="i" :data-http="msg.expectedHttp">
        <span class="steps-num" aria-hidden="true">{{ i+1 }}</span>
        <div><strong>{{ msg.fromName }} <span aria-hidden="true">→</span> {{ msg.toName }}</strong>
          <span class="steps-text">{{ msg.text }}<template v-if="msg.detail"> · <span :class="{ 'http-code': msg.expectedHttp }">{{ msg.detail }}</span></template></span></div>
      </li>
    </ol>
    <figcaption class="description">{{ caption }}<span> · </span>{{ t('Las flechas numeradas corresponden a los pasos del flujo.') }}</figcaption>
  </figure>
</template>

<style scoped>
.actor-head { display: flex; justify-content: center; align-items: center; height: 100%; }
.actor-pill {
  display: inline-flex; align-items: center; justify-content: center; gap: var(--space-2); max-width: 100%; box-sizing: border-box;
  padding: 0.4rem 0.9rem; border-radius: var(--radius-pill); background: var(--c-bg); color: var(--c-text);
  font-family: var(--font-sans), system-ui, sans-serif; font-variation-settings: "ROND" var(--roundness-ui); font-size: 13px; font-weight: var(--type-weight-ui); line-height: 1.2; white-space: nowrap;
}
.actor-pill :deep(.service-icon) { vertical-align: 0; }

.controls, .views { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
.views button { cursor: pointer; color: var(--c-text-2); font: inherit; background: transparent; border: 0; }
.controls { gap: var(--space-3); }
.controls h3 { margin: 0; margin-inline-end: auto; font-size: var(--type-scale-sm); }
.controls h3 small { display: inline-block; margin-inline-start: var(--space-2); color: var(--c-text-2); font: 400 var(--type-scale-xs)/1.4 var(--font-mono), monospace; overflow-wrap: anywhere; }
.views { flex-wrap: nowrap; gap: 0; padding: 3px; border-radius: var(--radius-pill); background: var(--c-surface-2); }
.views button { padding: var(--space-1) var(--space-3); border-radius: var(--radius-pill); font-size: var(--type-scale-xs); }
.views button[aria-pressed=true] { background: var(--c-text); color: var(--c-bg); }
.replay { display: flex; align-items: center; gap: var(--space-1); }
.replay svg { width: 15px; height: 15px; }
.diagram { container-type: inline-size; }
.projection { margin-top: var(--space-2); }
.projection.with-aside { display: grid; align-items: start; gap: var(--space-3); grid-template-columns: minmax(0, 1fr) minmax(16rem, 19rem); }
.with-aside .frame { grid-column: 1; grid-row: 1; }
.with-aside :slotted(aside) { grid-column: 2; grid-row: 1; }
.frame { max-width: 100%; min-width: 0; overscroll-behavior-x: contain; }
.map { min-width: 900px; max-width: 1060px; margin-inline: auto; }
.sequence .dg-mono { font-size: 11.5px; }
.sequence .dg-ui { font-size: 13px; }
.sequence .step { font-size: 10px; }
.sequence .payload { fill: var(--c-text); font-weight: 600; }
.sequence [data-http] .dg-arrow { stroke: var(--http-mark); }
.sequence [data-http] .dg-head { fill: var(--http-mark); }
.sequence .http-code { fill: var(--http-ink); }
@container (max-width: 66rem) {
  .projection.with-aside { grid-template-columns: minmax(0, 1fr); }
  .with-aside :slotted(aside), .with-aside .frame { grid-column: 1; grid-row: auto; }
}
.sub { font-size: 11px; }
.steps { display: none; list-style: none; margin: var(--space-3) 0 0; padding: 0; gap: var(--space-3); }
.steps li { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: var(--space-3); align-items: start; }
.steps li > div { display: grid; gap: 2px; font-size: var(--type-scale-xs); }
.steps strong { font-weight: var(--type-weight-ui); }
.steps-text { font-family: var(--font-mono), ui-monospace, monospace; color: var(--c-text-2); overflow-wrap: anywhere; }
.steps-num { display: grid; place-items: center; width: 1.25rem; height: 1.25rem; border-radius: 50%; background: var(--c-text); color: var(--c-bg);
  font: 700 0.6875rem/1 var(--font-mono), ui-monospace, monospace; }
@container (max-width: 40rem) {
  .frame, .views, .replay { display: none; }
  .steps { display: grid; }
}
.description { overflow-wrap: anywhere; }
@media (max-width: 650px) {
  .controls h3 { width: 100%; }
}
</style>
