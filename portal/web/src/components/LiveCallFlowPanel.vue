<script>
// Panel of the floating live call flow. Behaviour in lib/liveCallFlow.js; data from LiveCallFlow.vue.
import logic from "../lib/liveCallFlow.js";
import ServiceIcon from "./ServiceIcon.vue";
import PermissionLayers from "./trace/PermissionLayers.vue";
import "../styles/live-flow.css";

export default { ...logic, components: { ServiceIcon, PermissionLayers } };
</script>

<template>
    <aside class="lcf" :class="{'lcf-expanded': expanded}" :style="{bottom: bottom + 'px'}" :aria-label="messages.title">
      <transition name="lcf-panel" @after-leave="place" @after-enter="place">
        <section v-if="expanded" :id="panelId" class="lcf-panel" :style="panelStyle">
          <header class="lcf-heading">
            <button type="button" class="lcf-resize" :aria-label="t(size.full ? 'Restaurar tamaño' : 'Ampliar panel')"
                    :aria-describedby="panelId + '-resize-help'" :title="messages.resize"
                    @pointerdown="startResize" @pointermove="moveResize" @lostpointercapture="endResize"
                    @click="toggleSize" @dblclick="resetSize" @keydown.home.prevent="resetSize" @keydown="nudgeSize">
              <svg viewBox="0 0 24 24" width="21" height="21" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
                <path :d="size.full ? 'M3 9h6V3m12 12h-6v6M9 9 3 3m12 12 6 6' : 'M3 9V3h6m12 12v6h-6M3 3l6 6m12 12-6-6'"/>
              </svg>
            </button>
            <span class="lcf-visually-hidden" :id="panelId + '-resize-help'">{{ t('Arrastra o usa las flechas para ajustar el tamaño. Pulsa para ampliar o restaurar.') }}</span>
            <div class="lcf-title"><h2>{{ messages.title }}</h2><div class="lcf-meta">
              <span>{{ t(snapshot.operation || messages.eyebrow) }}</span>
              <span class="lcf-status" :class="{'lcf-running': snapshot.busy}" role="status">{{ stateLabel }}</span>
            </div></div>
            <a v-if="snapshot.authenticated && snapshot.traceId && !snapshot.busy" class="btn btn-ink lcf-open-trace"
               :href="'/trazas?id=' + encodeURIComponent(snapshot.traceId)">{{ messages.trace }} <span aria-hidden="true">→</span></a>
          </header>
          <div class="lcf-body">
          <div v-if="!snapshot.authenticated" class="lcf-empty"><p>{{ messages.anonymous }}</p><a href="/auth/login">{{ messages.login }}</a></div>
          <div v-else ref="scroll" class="lcf-scroll" tabindex="0" :aria-label="messages.scroll" @scroll="onScroll">
            <div class="lcf-sequence" :style="{width: width + 'px'}">
              <div class="lcf-actors">
                <div v-for="actor in actors" :key="actor.id" class="lcf-actor">
                  <span><ServiceIcon :service="actor.id" :size="16"/>{{ actor.name }}</span>
                </div>
              </div>
              <div class="lcf-lines" aria-hidden="true"><i v-for="actor in actors" :key="actor.id" :style="{left: x(actor.id) + 'px'}"></i></div>
              <p v-if="!calls.length" class="lcf-empty">{{ snapshot.busy ? messages.waiting : messages.empty }}</p>
              <transition-group name="lcf-call" tag="div">
                <component v-for="(call, index) in calls" :key="trace + call.id" :is="inspectable(call) ? 'button' : 'div'"
                     :type="inspectable(call) ? 'button' : undefined" class="lcf-call" :data-http="call.http_status" :style="{'transition-delay': call.delay + 'ms'}"
                     :class="{'lcf-active': call.active, 'lcf-error': call.state === 'error', 'lcf-picked': call.id === layerCall?.id}"
                     :aria-label="inspectable(call) ? t('Ver permisos del paso {step}. {title}', {step:index + 1, title:t(call.title)}) : undefined"
                     :aria-pressed="inspectable(call) ? call.id === layerCall?.id : undefined"
                     @click="inspectable(call) && (layerId = call.id)">
                  <svg :viewBox="'0 0 ' + width + ' 70'" role="img" :aria-label="(index + 1) + '. ' + actorName(call.source || 'lumen') + ' → ' + actorName(call.target) + ': ' + t(call.title) + '. ' + result(call)">
                    <title>{{ t(call.title) }} · {{ result(call) }}</title>
                    <text :x="Math.min(x(call.source || 'lumen'), x(call.target)) + 8" y="13" class="lcf-call-title">{{ index + 1 }}. {{ t(call.title) }}</text>
                    <path :d="'M ' + x(call.source || 'lumen') + ' 25 H ' + x(call.target)" class="lcf-outbound" pathLength="1"/>
                    <path d="M -5 -4 L 0 0 L -5 4" :transform="arrowHead(call.source || 'lumen', call.target, 25)"/>
                    <circle :cx="x(call.source || 'lumen')" cy="25" r="3" class="lcf-origin"/>
                    <text v-if="call.active" :x="Math.min(x(call.source || 'lumen'), x(call.target)) + 8" y="47" class="lcf-result">{{ messages.pending }}</text>
                    <g v-else class="lcf-return">
                      <text :x="Math.min(x(call.source || 'lumen'), x(call.target)) + 8" y="47" class="lcf-result">{{ result(call) }}</text>
                      <path :d="'M ' + x(call.target) + ' 56 H ' + x(call.source || 'lumen')" stroke-dasharray="4 4"/>
                      <path d="M -5 -4 L 0 0 L -5 4" :transform="arrowHead(call.target, call.source || 'lumen', 56)"/>
                    </g>
                  </svg>
                </component>
              </transition-group>
            </div>
          </div>
          <section v-if="snapshot.authenticated && layerCall" class="lcf-layers" :aria-label="t('Permisos de la llamada a Vault')">
            <PermissionLayers compact :layers="{ mode: layerCall.layer_mode, layers: layerCall.layers }" :http-status="layerCall.http_status" />
            <div class="lcf-layers-copy">
              <span class="lcf-eyebrow">{{ t('Permisos de Vault') }}</span>
              <strong>{{ t('Paso {step}', {step: calls.indexOf(layerCall) + 1}) }} · {{ t(layerCall.title) }}</strong>
              <span v-if="labIdentity(layerCall)" class="lcf-layer-mode">{{ labIdentity(layerCall) }}</span>
              <span class="lcf-verdict http-code" :data-http="layerCall.http_status">{{ layerOutcome }}</span>
              <span v-if="layerCall.layer_mode === 'obo'" class="lcf-layer-mode">{{ t('Persona ∩ techo del agente ∩ RAR') }}</span>
              <span v-else-if="layerCall.layer_mode === 'agent'" class="lcf-layer-mode">{{ t('Políticas del agente ∩ RAR') }}</span>
              <div class="lcf-layer-chips">
                <span v-for="(label, key) in messages.layerNames" :key="key" class="lcf-layer-chip"
                      :class="'is-' + layerCall.layers[key]" :style="{'--layer': 'var(--layer-' + key + ')'}"
                      :title="messages.layerStates[layerCall.layers[key]] || messages.layerStates.unknown">
                  {{ label }}<span class="lcf-visually-hidden">, {{ messages.layerStates[layerCall.layers[key]] || messages.layerStates.unknown }}</span>
                </span>
              </div>
              <a v-if="!snapshot.busy && ['obo', 'agent'].includes(layerCall.layer_mode)" :href="'/trazas?id=' + encodeURIComponent(trace) + '&paso=' + encodeURIComponent(layerCall.id)">{{ t('Ver decisión de Vault') }}</a>
            </div>
          </section>
          </div>
        </section>
      </transition>
      <button ref="toggle" type="button" class="lcf-chip" @click="toggle" :aria-expanded="expanded" :aria-controls="panelId" :aria-label="expanded ? messages.collapse : messages.expand">
        <span class="lcf-dot" :class="{'lcf-running': snapshot.busy, 'lcf-dot-error': snapshot.failed}" aria-hidden="true"></span>
        <span>{{ messages.title }}</span><span class="lcf-chip-meta">{{ calls.length }} {{ calls.length === 1 ? messages.hop : messages.hops }}<template v-if="lastDestination"> · {{ lastDestination }}</template></span>
        <span class="lcf-chevron" :class="{'lcf-chevron-open': expanded}" aria-hidden="true">⌃</span>
      </button>
    </aside>
</template>
