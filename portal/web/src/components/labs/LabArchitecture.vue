<script setup lang="ts">
import { computed, ref } from "vue";
import { cibaGraph } from "../../lib/cibaLab";
import LabDisclosure from "./LabDisclosure.vue";
import { delegatedGraph, rarCases, isRarCase, sqlCases, type RarCase, type Comparison } from "../../lib/delegatedLab";
import ArchitectureDiagram from "../ArchitectureDiagram.vue";
import { addWire, type Diagram } from "../../lib/architectureDiagram";
import { t } from "../../lib/i18n";
import { isRegistryCase, registryCases, registryGraph, type RegistryCase } from "../../lib/registryLab";
import "../../styles/diagram.css";

type AutonomousCase = "autonomo" | "rar" | "revocacion" | "deshabilitar" | "eliminar";
const props = defineProps<{ scenario: AutonomousCase | RegistryCase | RarCase | "revocacion-sql" | "ciba"; person: string; agent: string; comparison?: Comparison; cibaStatus?: string }>();
const view = ref<"architecture" | "flow">("architecture");

const titles: Record<AutonomousCase, string> = {
  autonomo: "Lectura de dos secretos KV",
  rar: "Cuatro JWT y nueve llamadas a Transit",
  revocacion: "Revocación selectiva de A",
  deshabilitar: "Deshabilitar y reactivar la entidad",
  eliminar: "Eliminar y reconstruir la entidad",
};

const title = computed(() => {
  const id = props.scenario;
  if (id === "ciba") return "Aprobar una solicitud con Verify";
  if (isRegistryCase(id)) return registryCases[id].title;
  if (isRarCase(id)) return rarCases[id].title;
  return id === "revocacion-sql" ? sqlCases[id].title : titles[id];
});
const graph = computed<Diagram>(() => {
  const scenario = props.scenario;
  if (scenario === "ciba") return cibaGraph(props.cibaStatus);
  if (isRegistryCase(scenario)) return registryGraph(scenario, props.person);
  if (isRarCase(scenario) || scenario === "revocacion-sql") return delegatedGraph(scenario, props.person, props.agent, props.comparison);
  const operator = ["revocacion", "deshabilitar", "eliminar"].includes(scenario);
  const g: Diagram = {
    nodes: [
      { id: "person", name: props.person || t("Alice o Bob"), icon: "person", sub: t("Sesión del portal"), x: 125, y: 210 },
      { id: "agent", name: t("Agente de prueba"), icon: "lumen", sub: "serie-lab-agente", x: 443, y: 210 },
      { id: "verify", name: "IBM Verify", icon: "verify", sub: "OAuth 2.0", x: 443, y: 64 },
      ...(operator ? [{ id: "operator", name: t("Operador del portal"), icon: "operator", sub: "AppRole", x: 821, y: 64 }] : []),
      { id: "vault", name: "Vault Enterprise", icon: "vault", sub: "namespace serie-lab", x: 821, y: 210 },
    ],
    messages: [], wires: [],
  };
  function message(connection: string, from: string, to: string, label: string, detail = "", phase = "", expectedHttp?: number) {
    g.messages.push({ connection, from, to, text: t(label), detail: t(detail), phase: t(phase), reply: false, expectedHttp });
  }
  function issue(label: string, detail: string, phase = "") {
    message("issue", "agent", "verify", label, detail, phase);
  }
  function check(label: string, status: number, phase = "") {
    message("check", "agent", "vault", label, t("HTTP previsto {status}", { status }), phase, status);
  }
  function admin(label: string, detail: string, phase = "") {
    message("admin", "operator", "vault", label, detail, phase);
  }
  function operatorLogin() {
    admin("Autenticar el AppRole del operador", "POST auth/serie-lab-operador/login", "Operación de control");
  }

  message("start", "person", "agent", "Iniciar la prueba en el portal", "El agente usa su identidad propia en Vault.");
  if (scenario === "autonomo") {
    issue("Solicitar un JWT con lectura para ambas rutas", "client_credentials · scope openid");
    check("GET kv/data/permitido", 200);
    check("GET kv/data/restringido", 403);
  } else if (scenario === "rar") {
    issue("Solicitar el JWT de control", "update · transit/encrypt/serie-lab", "Parámetro obligatorio");
    issue("Solicitar el JWT que exige key_version", 'required_parameters = ["key_version"]');
    check("Control · cifrar sin key_version", 200);
    check("Parámetro obligatorio · cifrar con key_version 1", 200);
    check("Parámetro obligatorio · omitir key_version", 403);
    issue("Solicitar el JWT limitado a la versión 1", 'allowed_parameters = {"plaintext": [], "key_version": ["1"]}', "Valores permitidos");
    check("Lista permitida · cifrar con key_version 1", 200);
    check("Control · cifrar con key_version 0", 200);
    check("Lista permitida · cifrar con key_version 0", 403);
    issue("Solicitar el JWT que prohíbe los lotes", 'denied_parameters = {"batch_input": []}', "Parámetro prohibido");
    check("Lotes prohibidos · cifrar un elemento sin batch_input", 200);
    check("Control · cifrar un lote con batch_input", 200);
    check("Lotes prohibidos · enviar batch_input", 403);
  } else if (scenario === "revocacion") {
    issue("Solicitar el JWT A", "read · kv/data/permitido", "Antes de revocar");
    issue("Solicitar el JWT B de control", "read · kv/data/permitido");
    check("Leer kv/data/permitido con A", 200);
    check("Leer kv/data/permitido con B", 200);
    operatorLogin();
    admin("Revocar A mediante su emisor y su jti", "POST auth/token/revoke-oauth");
    check("Volver a leer con A antes de su caducidad", 403, "Después de revocar");
    check("Volver a leer con el token B de control", 200);
  } else {
    const remove = scenario === "eliminar";
    issue("Solicitar un JWT para leer el marcador", "read · kv/data/permitido", "Control inicial");
    check("Leer el marcador con la entidad activa", 200);
    operatorLogin();
    admin("Comprobar la entidad, su alias y su registro", "serie-lab-agente");
    admin(remove ? "Eliminar la entidad desechable" : "Deshabilitar la entidad desechable",
      remove ? "DELETE identity/entity/name/serie-lab-agente" : 'POST identity/entity/name/serie-lab-agente · disabled=true');
    check("Repetir la lectura con el JWT inicial", 403, "Entidad modificada");
    admin(remove ? "Recrear la entidad y asignar su política" : "Reactivar la entidad y comprobar su política",
      "POST identity/entity/name/serie-lab-agente · disabled=false", "Restauración");
    admin("Comprobar el alias y crearlo si falta", "POST identity/entity-alias");
    admin("Comprobar el registro y repararlo si cambió el ID de la entidad", "agent-registry/register");
    check("Leer de nuevo con el mismo JWT tras la restauración", 200, "Control final");
  }

  addWire(g, "start", [[210,210],[358,210]], t("Iniciar prueba"), [284,193], [284,210]);
  addWire(g, "issue", [[443,163],[443,111]], "OAuth 2.0", [429,142], [443,137], "end");
  const resource = scenario === "rar" ? "Transit" : "KV v2";
  addWire(g, "check", [[528,210],[736,210]], resource + " · JWT", [632,193], [632,210]);
  if (operator) addWire(g, "admin", [[821,111],[821,163]], "AppRole", [807,142], [821,137], "end");
  return g;
});
</script>

<template>
  <LabDisclosure class="lab-visual card" :data-view="view" :title="t('Recorrido previsto')" :detail="t(title)">
    <ArchitectureDiagram v-model:view="view" :graph="graph" :scenario="'lab-' + scenario"
      :title="t(title)"
      :caption="t(scenario === 'revocacion-sql' ? 'El flujo muestra los resultados previstos de Vault y MySQL. La traza recoge las respuestas observadas.' : 'Los códigos HTTP indican el resultado esperado. Al ejecutar la prueba, la traza muestra las respuestas recibidas.')"/>
    <p v-if="view === 'architecture'" class="small muted scroll-hint">{{ t('Desliza el diagrama para ver los demás componentes o abre Flujo para leer los pasos.') }}</p>
  </LabDisclosure>
</template>

<style scoped>
.lab-visual { min-width: 0; container: lab-diagram / inline-size; }
.lab-visual :deep(.map) { width: 100%; min-width: 0; }
.lab-visual :deep(.diagram .controls h3) { display:none; }
.scroll-hint { display: none; }
@container lab-diagram (max-width: 40rem) {
  .scroll-hint { display: block; margin-top: var(--space-2); }
  .lab-visual :deep(.diagram .controls .views) { display: flex; }
  .lab-visual[data-view="architecture"] :deep(.diagram .frame) { display: block; }
  .lab-visual[data-view="architecture"] :deep(.diagram .steps) { display: none; }
  .lab-visual[data-view="architecture"] :deep(.diagram .replay) { display: flex; }
  .lab-visual[data-view="architecture"] :deep(.diagram .map) { min-width: 46rem; }
}
</style>
