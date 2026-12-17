<script setup lang="ts">
// Native modal dialog (focus trap, Esc and backdrop come from the browser). The parent mounts it with v-if, so
// closing removes its content, including any revealed value, from the DOM.
import { onMounted, ref } from "vue";
defineProps<{ title: string }>();
const emit = defineEmits<{ close: [] }>();
const dialog = ref<HTMLDialogElement>();
onMounted(() => dialog.value?.showModal());
</script>

<template>
  <dialog ref="dialog" class="card modal" :aria-label="title" @close="emit('close')" @click.self="dialog?.close()">
    <div class="stack">
      <h2 class="display modal-title">{{ title }}</h2>
      <slot />
    </div>
  </dialog>
</template>

<style scoped>
.modal { width: min(38rem, 92vw); max-height: 90vh; overflow: auto; color: var(--c-text); }
.modal::backdrop { background: color-mix(in srgb, var(--c-bg) 70%, transparent); }
.modal-title { font-size: var(--type-scale-lg); line-height: var(--type-leading-snug); }
</style>
