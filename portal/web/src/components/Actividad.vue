<script setup lang="ts">
import { t } from "../lib/i18n";
import {onMounted, onBeforeUnmount, ref} from "vue";
import {api} from "../lib/api";
import {loadSession} from "../lib/session";
const signed=ref(false), scope=ref(""), pasos=ref<{ruta:string;http:number}[]>([]);
let revision=0;
async function leer(){
  const n=++revision;
  try {
    if(!(await loadSession()).authenticated) return;
    const r=await api.get("/api/actividad");
    if(n===revision){signed.value=true;scope.value=r.ambito;pasos.value=r.vault;}
  } catch { if(n===revision){signed.value=false;pasos.value=[];scope.value="";} }
}
onMounted(()=>{leer();window.addEventListener("lumen:activity",leer);});
onBeforeUnmount(()=>window.removeEventListener("lumen:activity",leer));
</script>
<template>
  <details v-if="signed" class="actividad" open>
    <summary class="ui">{{ t('Actividad de la sesión') }}</summary>
    <p v-if="scope" class="small"><strong>{{ t('Última consulta al LLM') }}</strong><br>{{t(scope)}}</p>
    <ol v-if="pasos.length"><li v-for="(paso,i) in pasos" :key="i"><code>{{paso.ruta}}</code><span :class="{deny:paso.http===403}">HTTP {{paso.http}}</span></li></ol>
    <p v-else class="small muted">{{ t('Sin llamadas a Vault desde la última consulta.') }}</p>
  </details>
</template>
<style scoped>
.actividad{padding:var(--space-4);border-radius:var(--radius-md);background:var(--c-surface)}summary{cursor:pointer}p,ol{margin-top:var(--space-3)}ol{list-style:none;padding:0;display:grid;gap:.45rem}li{border-top:1px solid var(--c-border);padding-top:.4rem;font-size:.81rem}code{overflow-wrap:anywhere}li span{display:block;color:var(--c-text-2)}.deny{font-weight:bold;color:var(--color-accent-strong)}
</style>
