<script setup lang="ts">
import { computed } from "vue";
import ChoiceMenu from "../ChoiceMenu.vue";
import { t } from "../../lib/i18n";
import type { Trace } from "./types";

const props = defineProps<{ actors: Trace["actors"]; modelValue: string }>();
const emit = defineEmits<{ "update:modelValue": [id: string] }>();
const choices = computed(() => [
  { id: "", label: t("Todos los servicios") },
  ...props.actors.map(actor => ({ id: actor.id, label: actor.name, icon: actor.id })),
]);
const selected = computed(() => choices.value.find(actor => actor.id === props.modelValue) ?? choices.value[0]);
</script>

<template>
  <ChoiceMenu inline :label="t('Destino')" :menu-label="t('Destino de las llamadas')" :options="choices"
              :trigger-label="t('Filtrar por destino, {name}', {name: selected.label})" :model-value="selected.id"
              @update:model-value="emit('update:modelValue', $event)"/>
</template>
