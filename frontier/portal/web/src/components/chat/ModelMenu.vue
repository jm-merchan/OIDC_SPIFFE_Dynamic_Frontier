<script setup lang="ts">
// Which model answers the next question, chosen from the composer. The server validates the choice; the tab
// stores only the identifier. The menu opens upwards because the composer sits at the bottom of the conversation.
import { nextTick, onBeforeUnmount, onMounted, ref } from "vue";
import { t } from "../../lib/i18n";
type Provider = {id:string; label:string; selected:boolean; configured:boolean; hint:string};

const props = defineProps<{ providers: Provider[]; model: string; busy: boolean }>();
const emit = defineEmits<{ choose: [id: string] }>();
const open = ref(false);
const root = ref<HTMLElement>();
const trigger = ref<HTMLButtonElement>();

const items = () => Array.from(root.value?.querySelectorAll<HTMLButtonElement>('[role="menuitemradio"]:not(:disabled)') || []);

async function toggle(show = !open.value) {
  open.value = show;
  if (!show) return;
  await nextTick();
  (items().find((item) => item.getAttribute("aria-checked") === "true") || items()[0])?.focus();
}
function close(refocus = true) {
  if (!open.value) return;
  open.value = false;
  if (refocus) trigger.value?.focus();
}
function move(step: number) {
  const list = items();
  if (!list.length) return;
  list[(list.indexOf(document.activeElement as HTMLButtonElement) + step + list.length) % list.length]?.focus();
}
function choose(provider: Provider) {
  close();
  if (!provider.selected) emit("choose", provider.id);
}
function outside(event: MouseEvent) {
  if (!root.value?.contains(event.target as Node)) close(false);
}
onMounted(() => document.addEventListener("pointerdown", outside));
onBeforeUnmount(() => document.removeEventListener("pointerdown", outside));
</script>

<template>
  <div ref="root" class="model-menu" @keydown.esc.stop="close()">
    <button ref="trigger" type="button" class="trigger" aria-haspopup="menu" :aria-expanded="open" :disabled="busy"
            :aria-label="t('Seleccionar proveedor')" @click="toggle()" @keydown.down.prevent="toggle(true)" @keydown.up.prevent="toggle(true)">
      <span>{{ props.providers.find((p) => p.selected)?.label }}</span>
      <span class="model break" aria-live="polite">{{ model }}</span>
      <svg class="chevron" :class="{ up: open }" viewBox="0 0 12 12" width="12" height="12" aria-hidden="true"><path d="M2.5 4.5 6 8l3.5-3.5" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>
    </button>
    <div v-if="open" class="menu" role="menu" :aria-label="t('Proveedor de inteligencia artificial')"
         @keydown.down.prevent="move(1)" @keydown.up.prevent="move(-1)" @keydown.tab="close(false)">
      <span class="label heading">{{ t('Modelo') }}</span>
      <button v-for="provider in providers" :key="provider.id" type="button" class="item" role="menuitemradio"
              :aria-checked="provider.selected" :disabled="!provider.configured" :title="provider.hint" @click="choose(provider)">
        <span class="name">{{ provider.label }}</span>
        <span class="small muted detail">{{ provider.configured ? provider.hint : t('No configurado') }}</span>
        <svg v-if="provider.selected" class="check" viewBox="0 0 12 12" width="12" height="12" aria-hidden="true"><path d="M2.5 6.5 5 9l4.5-5.5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>
      </button>
      <p class="small muted note">{{ t('Puedes cambiar para la siguiente consulta.') }}</p>
    </div>
  </div>
</template>

<style scoped>
.model-menu { position: relative; min-width: 0; }
.trigger {
  display: inline-flex; align-items: center; gap: var(--space-2); max-width: 100%; cursor: pointer;
  padding: var(--space-1) var(--space-3); border: 0; border-radius: var(--radius-pill); background: var(--c-surface-2);
  color: var(--c-text); font-size: var(--type-scale-sm); font-weight: var(--type-weight-ui);
}
.trigger:hover:not(:disabled), .trigger[aria-expanded="true"] { background: var(--c-border); }
.trigger:disabled { opacity: 0.5; cursor: not-allowed; }
.model { color: var(--c-text-3); font-weight: 400; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.chevron { flex: none; color: var(--c-text-3); transition: transform 0.15s ease; }
.chevron.up { transform: rotate(180deg); }
.menu {
  position: absolute; right: 0; bottom: calc(100% + var(--space-2)); z-index: 20; width: 22rem; max-width: 80vw;
  display: flex; flex-direction: column; gap: var(--space-1); padding: var(--space-2);
  border: 1px solid transparent; border-radius: var(--radius-md); background: var(--c-surface);
  box-shadow: 0 12px 32px rgb(0 0 0 / 0.12);
}
.heading { padding: var(--space-2) var(--space-3) var(--space-1); }
.item {
  display: flex; align-items: center; gap: var(--space-3); width: 100%; text-align: left; cursor: pointer;
  padding: var(--space-2) var(--space-3); border: 0; border-radius: var(--radius-sm); background: transparent;
  color: var(--c-text); font-size: var(--type-scale-sm);
}
.item:hover:not(:disabled), .item:focus-visible { background: var(--c-surface-2); outline: 0; }
.item:disabled { color: var(--c-text-3); cursor: not-allowed; }
.name { font-weight: var(--type-weight-ui); }
.detail { margin-left: auto; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.check { flex: none; color: var(--color-accent-strong); }
.note { margin: var(--space-1) 0 0; padding: var(--space-2) var(--space-3) var(--space-1); border-top: 1px solid var(--c-border); }
@media (prefers-reduced-motion: reduce) { .chevron { transition: none; } }
</style>
