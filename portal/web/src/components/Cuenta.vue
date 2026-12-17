<script setup lang="ts">
import { t } from "../lib/i18n";
import {onMounted, ref} from "vue";
import {loadSession, logout} from "../lib/session";
import type {SessionInfo} from "../lib/api";

const sesion = ref<SessionInfo>();
onMounted(async () => { sesion.value = await loadSession(); });
function tema() {
  const root = document.documentElement;
  const dark = root.dataset.theme ? root.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  root.dataset.theme = dark ? "light" : "dark";
  try { localStorage.setItem("theme", root.dataset.theme); } catch {}
}
</script>
<template>
  <div class="row">
    <span v-if="sesion?.authenticated" class="pill">{{ sesion.name }} · {{ t(sesion.role_label) }}</span>
    <button class="btn btn-ghost btn-icon" :title="t('Cambiar tema')" :aria-label="t('Cambiar tema')" @click="tema">◐</button>
    <button v-if="sesion?.authenticated" class="btn" @click="logout">{{ t('Cambiar usuario') }}</button>
    <a v-else class="btn btn-accent" href="/auth/login">{{ t('Entrar con Verify') }}</a>
  </div>
</template>
