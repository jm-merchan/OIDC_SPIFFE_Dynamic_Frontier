<script setup lang="ts">
// The conversation. Lumen's answers are Markdown, rendered and then sanitized; what the user typed stays plain text.
import DOMPurify from "dompurify";
import { marked } from "marked";
import { t } from "../../lib/i18n";
import {routes} from "../../lib/frontier";
import type { ChatMessage } from "./types";

defineProps<{ messages: ChatMessage[] }>();

const purify = DOMPurify(window);
// Sources open beside the conversation and learn nothing about it.
purify.addHook("afterSanitizeAttributes", (node) => {
  if (node.tagName === "A") {
    node.setAttribute("target", "_blank");
    node.setAttribute("rel", "noopener noreferrer");
  }
});
const html = (text: string) => purify.sanitize(marked.parse(text, { async: false }) as string, { USE_PROFILES: { html: true } });
</script>

<template>
  <div class="messages">
    <div v-for="(message, index) in messages" :key="index" class="message" :class="'message-' + message.role">
      <span class="label">{{ message.role === 'user' ? t('Tú') : 'Lumen' }}<template v-if="message.route"> · {{ routes.find(r => r.id === message.route)?.label }} · {{ routes.find(r => r.id === message.route)?.method }}</template></span>
      <p v-if="message.role === 'user'" class="plain break">{{ message.text }}</p>
      <div v-else class="markdown break" v-html="html(message.text)"></div>
    </div>
  </div>
</template>

<style scoped>
.messages { display: flex; flex-direction: column; gap: var(--space-3); }
.message { display: flex; flex-direction: column; gap: var(--space-2); padding: var(--space-4); border-radius: var(--radius-md); font-size: var(--type-scale-sm); }
.message-user { align-self: flex-end; max-width: 85%; background: var(--c-surface-2); }
.message-assistant { background: var(--c-surface); border: 1px solid transparent; }
.plain { white-space: pre-wrap; }
.markdown { display: flex; flex-direction: column; gap: var(--space-3); min-width: 0; }
.markdown :deep(table) { width: 100%; border-collapse: collapse; font-size: var(--type-scale-xs); display: block; overflow-x: auto; }
.markdown :deep(th), .markdown :deep(td) { text-align: left; padding: var(--space-2) var(--space-3); border-bottom: 1px solid var(--c-border); vertical-align: top; }
.markdown :deep(th) { color: var(--c-text-3); font-weight: var(--type-weight-ui); }
.markdown :deep(ul), .markdown :deep(ol) { padding-left: var(--space-6); }
.markdown :deep(h1), .markdown :deep(h2), .markdown :deep(h3) { font-size: var(--type-scale-base); font-weight: var(--type-weight-ui); }
.markdown :deep(a) { color: var(--color-accent-strong); }
</style>
