<script setup lang="ts">
// Enter sends, Shift+Enter makes a new line. The class "composer" is the anchor of the floating live call flow.
import { ref } from "vue";
import { t } from "../../lib/i18n";

const props = defineProps<{ busy: boolean }>();
const emit = defineEmits<{ send: [text: string] }>();
const text = ref("");
const field = ref<HTMLTextAreaElement>();

function grow() {
  const el = field.value;
  if (!el) return;
  el.style.height = "auto";
  el.style.height = el.scrollHeight + "px";
}
function send() {
  const value = text.value.trim();
  if (!value || props.busy) return;
  text.value = "";
  emit("send", value);
  requestAnimationFrame(grow);
}
function onEnter(event: KeyboardEvent) {
  if (event.isComposing) return; // Enter that confirms an IME candidate is not "send"
  event.preventDefault();
  send();
}
</script>

<template>
  <div class="composer">
    <textarea ref="field" v-model="text" rows="2" maxlength="700" :aria-label="t('Tu mensaje')"
              :placeholder="t('Pregunta por las tarifas o solicitudes de Lumen…')" @input="grow" @keydown.enter.exact="onEnter"></textarea>
    <div class="row spread footer">
      <span class="small muted hint">{{ t('Enter para enviar · Mayús + Enter para nueva línea') }}</span>
      <!-- Controls that belong to the next question, such as the model choice. -->
      <div class="row tools"><slot />
      <button class="btn btn-accent btn-icon" type="button" :aria-label="t('Enviar mensaje')" :disabled="busy" @click="send">↑</button></div>
    </div>
  </div>
</template>

<style scoped>
.composer {
  display: flex; flex-direction: column; gap: var(--space-2); padding: var(--space-3) var(--space-4);
  border: 1px solid transparent; border-radius: var(--radius-md); background: var(--c-surface);
}
.composer:focus-within { border-color: var(--color-accent-strong); }
.footer { flex-wrap: nowrap; }
.tools { flex-wrap: nowrap; gap: var(--space-2); min-width: 0; margin-left: auto; }
.hint { min-width: 0; }
@media (max-width: 600px) { .hint { display: none; } }
textarea { width: 100%; border: 0; outline: 0; resize: none; background: transparent; max-height: 14rem; line-height: var(--type-leading-body); }
</style>
