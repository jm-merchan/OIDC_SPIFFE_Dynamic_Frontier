<script setup lang="ts" generic="T extends string | number">
import { computed, onBeforeUnmount, ref, useId } from "vue";
import ServiceIcon from "./ServiceIcon.vue";

const props = defineProps<{
  label: string;
  options: { id: T; label: string; icon?: string }[];
  modelValue?: T;
  inline?: boolean;
  triggerLabel?: string;
  menuLabel?: string;
}>();
const emit = defineEmits<{ "update:modelValue": [id: T] }>();
const selected = computed(() => props.options.find(option => option.id === props.modelValue));
const trigger = ref<HTMLButtonElement>();
const menu = ref<HTMLElement>();
const open = ref(false);
const id = useId();
const items = () => Array.from(menu.value?.querySelectorAll<HTMLButtonElement>('[role="menuitemradio"]') ?? []);

// Keep the panel alongside the control, including in scrollable dialogs and on narrow screens.
function place() {
  const panel = menu.value;
  const anchor = trigger.value?.getBoundingClientRect();
  if (!panel || !anchor) return;
  const edge = 8;
  const width = document.documentElement.clientWidth;
  const height = document.documentElement.clientHeight;
  if (anchor.bottom <= 0 || anchor.top >= height) {
    close(false);
    return;
  }
  const below = height - anchor.bottom - edge * 2;
  const above = anchor.top - edge * 2;
  panel.style.minWidth = Math.min(anchor.width, width - edge * 2) + "px";
  const upwards = below < panel.scrollHeight + 2 && above > below;
  panel.style.maxHeight = Math.max(0, upwards ? above : below) + "px";
  panel.style.left = Math.max(edge, Math.min(anchor.left, width - panel.offsetWidth - edge)) + "px";
  panel.style.top = (upwards ? anchor.top - edge - panel.offsetHeight : anchor.bottom + edge) + "px";
}
function stopTracking() {
  document.removeEventListener("scroll", place, true);
  window.removeEventListener("resize", place);
}
function toggling(event: Event) {
  open.value = (event as ToggleEvent).newState === "open";
  if (open.value) {
    document.addEventListener("scroll", place, {capture: true, passive: true});
    window.addEventListener("resize", place);
  } else stopTracking();
}
function show() {
  menu.value?.showPopover();
  place();
  (items().find(item => item.getAttribute("aria-checked") === "true") ?? items()[0])?.focus();
}
function close(refocus = true) {
  menu.value?.hidePopover();
  if (refocus) trigger.value?.focus({preventScroll: true});
}
function choose(value: T) {
  close();
  if (value !== props.modelValue) emit("update:modelValue", value);
}
function leave(event: FocusEvent) {
  const next = event.relatedTarget;
  if (open.value && next instanceof Node && !menu.value?.contains(next) && next !== trigger.value) close(false);
}
function navigate(event: KeyboardEvent) {
  const list = items();
  const current = list.indexOf(document.activeElement as HTMLButtonElement);
  let next: HTMLButtonElement | undefined;
  switch (event.key) {
    case "ArrowDown": next = list[(current + 1) % list.length]; break;
    case "ArrowUp": next = list[(current - 1 + list.length) % list.length]; break;
    case "Home": next = list[0]; break;
    case "End": next = list.at(-1); break;
    default:
      if (event.key.length !== 1 || !event.key.trim() || event.ctrlKey || event.altKey || event.metaKey) return;
      next = [...list.slice(current + 1), ...list.slice(0, current + 1)].find(item =>
        item.textContent?.trim().toLocaleLowerCase().startsWith(event.key.toLocaleLowerCase()));
  }
  if (next) { event.preventDefault(); next.focus(); }
}
onBeforeUnmount(stopTracking);
</script>

<template>
  <div class="choice-menu" :class="{ inline }" @focusout="leave">
    <label v-if="!inline" :for="id + '-button'" class="caption">{{ label }}</label>
    <button ref="trigger" :id="id + '-button'" type="button" class="trigger" aria-haspopup="menu" :aria-expanded="open"
            :aria-label="triggerLabel || [label, selected?.label].filter(Boolean).join(', ')" :aria-controls="id" :disabled="!options.length"
            :popovertarget="id" @click.prevent="open ? close() : show()" @keydown.down.prevent="show" @keydown.up.prevent="show">
      <span v-if="inline" class="caption">{{ label }}</span>
      <ServiceIcon v-if="selected?.icon" :service="selected.icon" :size="17"/>
      <span class="value">{{ selected?.label }}</span>
      <svg class="chevron" viewBox="0 0 12 12" width="12" height="12" aria-hidden="true">
        <path d="M2.5 4.5 6 8l3.5-3.5" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
    </button>
    <div ref="menu" :id="id" popover="auto" role="menu" :aria-label="menuLabel || label" class="menu"
         @beforetoggle="toggling" @keydown="navigate" @keydown.tab="close()" @keydown.esc.stop.prevent="close()">
      <button v-for="option in options" :key="option.id" type="button" role="menuitemradio" class="item" tabindex="-1"
              :aria-checked="option.id === modelValue" @click="choose(option.id)">
        <ServiceIcon v-if="option.icon" :service="option.icon" :size="18"/>
        <span>{{ option.label }}</span>
        <svg v-if="option.id === modelValue" class="check" viewBox="0 0 12 12" width="14" height="14" aria-hidden="true">
          <path d="M2.5 6.5 5 9l4.5-5.5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>
        </svg>
      </button>
    </div>
  </div>
</template>

<style scoped>
.choice-menu { display: grid; gap: var(--space-1); min-width: 0; max-width: 34rem; }
.choice-menu.inline { display: inline-flex; max-width: 100%; }
.caption { color: var(--c-text-2); font-size: var(--type-scale-xs); font-weight: var(--type-weight-text); }
.trigger, .item { font-size: var(--type-scale-sm); font-weight: var(--type-weight-ui); color: var(--c-text); cursor: pointer; }
.trigger { display: flex; align-items: center; gap: var(--space-2); min-width: 0; max-width: 100%; padding: var(--space-2) var(--space-3);
  border: 0; border-radius: var(--radius-pill); background: var(--c-surface-2); text-align: start; }
.trigger:disabled { opacity: .5; cursor: default; }
.trigger:hover:not(:disabled), .trigger[aria-expanded="true"] { background: var(--c-border); }
.value { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.inline .caption { font-size: inherit; }
.chevron { flex: none; margin-inline-start: auto; color: var(--c-text-2); transition: transform .15s ease; }
.trigger[aria-expanded="true"] .chevron { transform: rotate(180deg); }
.menu { position: fixed; inset: auto; margin: 0; box-sizing: border-box; width: 17rem; max-width: calc(100vw - 16px); overflow: auto;
  padding: var(--space-2); border: 1px solid var(--c-border); border-radius: var(--radius-md);
  background: var(--c-surface); color: var(--c-text); box-shadow: 0 12px 32px rgb(0 0 0 / .12); font-family: inherit; }
.item { display: flex; align-items: center; gap: var(--space-3); width: 100%; padding: var(--space-2) var(--space-3);
  text-align: start; border: 0; border-radius: var(--radius-sm); background: transparent; overflow-wrap: anywhere; }
.item + .item { margin-block-start: var(--space-1); }
.item:hover, .item:focus-visible { background: var(--c-surface-2); }
.item:focus-visible { outline-offset: -2px; }
.check { flex: none; margin-inline-start: auto; color: var(--color-accent-strong); }
@media (prefers-reduced-motion: reduce) { .chevron { transition: none; } }
</style>
