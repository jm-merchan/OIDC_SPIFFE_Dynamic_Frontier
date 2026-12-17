<script setup lang="ts">
// Icon of a service in a call flow. The image files are the originals in chatbot/static/service-icons: do not
// recolour or replace them. Lumen is drawn with the brand mark; people (no product logo) with a line glyph.
import { SERVICE_ICONS } from "../lib/icons";
defineProps<{ service: string; size?: number }>();
</script>

<template>
  <span v-if="service === 'lumen' || service === 'agent' || service === 'serie-ciba' || service.startsWith('serie-tarea-')" class="brand-mark service-icon" :style="{ width: (size || 18) + 'px', height: (size || 18) + 'px' }" aria-hidden="true"></span>
  <svg v-else-if="service === 'reader'" class="service-icon is-glyph" :style="{ width: (size || 18) + 'px', height: (size || 18) + 'px', minWidth: 0 }" viewBox="0 0 24 24" aria-hidden="true">
    <path d="M12 6.5c-2-1.6-5.3-2.1-9-1.4v13.2c3.7-.7 7-.2 9 1.4 2-1.6 5.3-2.1 9-1.4V5.1c-3.7-.7-7-.2-9 1.4Zm0 0v13"/>
  </svg>
  <svg v-else-if="service === 'operator'" class="service-icon is-glyph" :style="{ width: (size || 18) + 'px', height: (size || 18) + 'px', minWidth: 0 }" viewBox="0 0 24 24" aria-hidden="true">
    <path d="M12 2.5 20 6v5.5c0 4.7-3.1 8-8 10-4.9-2-8-5.3-8-10V6z M8.7 11.6l2.2 2.2 4.4-4.4"/>
  </svg>
  <svg v-else-if="service === 'person'" class="service-icon is-glyph" :width="size || 18" :height="size || 18" :style="{ width: (size || 18) + 'px', height: (size || 18) + 'px', minWidth: 0 }" viewBox="0 0 24 24" aria-hidden="true">
    <path d="M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm-7 9a7 7 0 0 1 14 0" />
  </svg>
  <img v-else-if="SERVICE_ICONS[service]" class="service-icon is-image" :src="SERVICE_ICONS[service]" alt="" :width="size || 18" :height="size || 18" draggable="false" />
</template>

<style scoped>
.service-icon { display: inline-block; flex: none; vertical-align: -0.2em; object-fit: contain; }
.service-icon.is-image { background: var(--icon-plate); border-radius: 4px; }
.service-icon.is-glyph { fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; color: var(--c-text-2); }
.brand-mark.service-icon { box-shadow: inset 0 0 0 4px var(--c-surface); }
</style>
