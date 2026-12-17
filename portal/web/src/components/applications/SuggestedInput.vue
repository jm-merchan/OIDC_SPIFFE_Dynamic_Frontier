<script setup lang="ts">
// A text field whose placeholder is a fictitious lab suggestion. Tab on an empty field accepts it and lets the
// browser move focus as usual; Shift+Tab and anything typed by hand keep the native behaviour.
import { t } from "../../lib/i18n";

const props = defineProps<{
  label: string;
  modelValue: string;
  suggestion: string;
  maxlength: number;
  type?: string;
  inputmode?: "text" | "numeric" | "tel" | "email";
  wide?: boolean;
  disabled?: boolean;
  /** Show the explicit "use test data" button (DNI and IBAN). */
  button?: boolean;
}>();
const emit = defineEmits<{ "update:modelValue": [value: string]; accept: []; change: [] }>();

function accept() {
  if (props.disabled || props.modelValue.trim()) return;
  emit("update:modelValue", props.suggestion);
  emit("accept");
}
function onTab(event: KeyboardEvent) {
  // No preventDefault: focus still moves to the next field.
  if (!event.shiftKey && !(event.target as HTMLInputElement).value.trim()) accept();
}
</script>

<template>
  <label class="field" :class="{ wide }">
    <span>{{ label }}</span>
    <span class="control">
      <input
        class="input" :type="type || 'text'" :inputmode="inputmode" :maxlength="maxlength" autocomplete="off"
        :placeholder="suggestion" :value="modelValue" :disabled="disabled"
        @input="emit('update:modelValue', ($event.target as HTMLInputElement).value)"
        @change="emit('change')" @keydown.tab="onTab"
      />
      <button
        v-if="button" class="btn btn-ghost btn-icon" type="button" tabindex="-1" :disabled="disabled"
        :aria-label="t('Usar dato de prueba para {label}', { label })" :title="t('Aceptar sugerencia de prueba · Tab')"
        @click="accept"
      >✦</button>
    </span>
  </label>
</template>

<style scoped>
.field { min-width: 0; }
.wide { grid-column: 1 / -1; }
.control { display: flex; align-items: center; gap: var(--space-1); min-width: 0; }
.control .input { min-width: 0; flex: 1; }
.control .btn { flex: none; }
@media (max-width: 520px) { .wide { grid-column: auto; } }
</style>
