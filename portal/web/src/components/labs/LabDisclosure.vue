<script setup lang="ts">
defineProps<{ title: string; detail?: string }>();
const expanded = defineModel<boolean>({ default: true });
</script>

<template>
  <details :open="expanded" @toggle="expanded = ($event.currentTarget as HTMLDetailsElement).open">
    <summary class="ui"><span>{{ title }}<small v-if="detail">{{ detail }}</small></span><i aria-hidden="true"></i></summary>
    <div class="disclosure-content"><slot/></div>
  </details>
</template>

<style scoped>
summary { display:flex; justify-content:space-between; align-items:center; gap:var(--space-3); cursor:pointer; font-weight:var(--type-weight-ui); list-style:none; }
summary::-webkit-details-marker { display:none; }
summary i { width:.65rem; height:.65rem; border:solid currentColor; border-width:0 2px 2px 0; transform:rotate(45deg); margin-right:.25rem; flex-shrink:0; }
details[open] > summary i { transform:rotate(225deg); }
summary small { margin-inline-start:.6em; color:var(--c-text-2); font-weight:400; }
.disclosure-content { display:grid; gap:var(--space-3); min-width:0; padding-block-start:var(--space-3); }
</style>
