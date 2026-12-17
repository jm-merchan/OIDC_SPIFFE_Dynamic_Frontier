<script setup lang="ts">
// Shown by a page island when GET /api/session says nobody is signed in, or an API call answers 401.
import { t } from "../lib/i18n";
defineProps<{ message?: string }>();

</script>

<template>
  <section class="card stack sign-in">
    <span class="label">{{ t('TU ESPACIO LUMEN') }}</span>
    <h1 class="display page-title">{{ message || t('Entra con Verify para continuar.') }}</h1>
    <p class="muted">{{ t('Accede a tus solicitudes con tu cuenta de Verify.') }}</p>
    <div><a class="btn btn-accent" href="/auth/login">{{ t('Entrar con Verify') }} ↗</a></div>
  </section>
</template>

<style scoped>
.sign-in { max-width: 34rem; margin: var(--space-12) auto; }
</style>
