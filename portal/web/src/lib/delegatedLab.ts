import { addWire, type Diagram } from "./architectureDiagram";
import { t } from "./i18n";

export const rarCases = {
  "rar-permitidos": { title: "Permitir una versión de cifrado", goal: "Comprueba cómo compara Vault los nombres, tipos y valores de allowed_parameters.", expected: ["Compara la versión permitida con otro valor, un campo adicional y el mismo valor enviado como número."] },
  "rar-prohibidos": { title: "Prohibir el cifrado por lotes", goal: "Compara cifrar un dato y enviar dos datos en batch_input.", expected: ["Con permiso de cifrado, el RAR admite la petición individual y deniega el lote."] },
  "rar-obligatorios": { title: "Exigir una versión explícita", goal: "Observa qué cambia al exigir key_version en la petición a Transit.", expected: ["Con permiso de cifrado, el RAR admite las dos versiones explícitas y deniega el cuerpo que omite key_version."] },
  "rar-combinados": { title: "Combinar las tres restricciones", goal: "Aplica valores permitidos, valores prohibidos y parámetros obligatorios a la misma ruta.", expected: ["Un valor prohibido prevalece aunque también figure en la lista permitida.", "Compara también un valor fuera de la lista y un cuerpo que omite key_version."] },
  "rar-transform": { title: "Exigir la transformación elegida", goal: "Compara las mismas peticiones a Transform con y sin una regla que exija transformation.", expected: ["Con permiso de codificación, el RAR admite la transformación explícita y deniega la implícita."] },
  "rar-revelado": { title: "Delegar el revelado de un solo perfil", goal: "Compara dos textos cifrados ficticios con un RAR que sólo admite el perfil aprobado.", expected: ["Con permiso de revelado, el control admite ambos perfiles. El token restringido sólo permite el aprobado."] },
} as const;
export type RarCase = keyof typeof rarCases;
export function isRarCase(key: string): key is RarCase { return Object.hasOwn(rarCases, key); }

export const sqlCases = {
  "revocacion-sql": { title: "Revocar una credencial SQL en cascada", goal: "Sigue dos credenciales SQL de lectura vinculadas a dos JWT delegados. Sólo se revoca el JWT A.", expected: ["Al principio ambos JWT obtienen credenciales y ambas conexiones ejecutan SELECT 1.", "Antes del vencimiento, Vault rechaza A y retira su lease. Una nueva conexión con la credencial A falla.", "B conserva el acceso a Vault, su lease y una conexión SQL operativa. El operador limpia los leases al terminar."] },
} as const;

export interface Comparison {
  path: string; baseline_http: number; parameters: Record<string, unknown>;
  cases: {id: string; label: string; payload: Record<string, unknown>; allowed: boolean}[];
}

export function delegatedGraph(id: RarCase | "revocacion-sql", person: string, agent: string, comparison?: Comparison): Diagram {
  const sql = id === "revocacion-sql";
  const actor = sql ? "reader" : "lumen";
  const graph: Diagram = {
    nodes: [
      { id: "person", name: person || t("Alice o Bob"), icon: "person", sub: t("Sesión de Verify"), x: 110, y: 217 },
      { id: actor, name: sql ? t("Lector delegado") : "Lumen", icon: "lumen", sub: sql ? "serie-lab-lector" : agent || t("Agente delegado"), x: 417, y: 217 },
      { id: "verify", name: "IBM Verify", icon: "verify", sub: "OAuth 2.0 · STS", x: 417, y: 64 },
      ...(sql ? [
        { id: "operator", name: t("Operador del portal"), icon: "operator", sub: "AppRole", x: 816, y: 64 },
        { id: "mysql", name: "MySQL", icon: "mysql", sub: t("Conexión nueva"), x: 620, y: 326 },
      ] : []),
      { id: "vault", name: "Vault Enterprise", icon: "vault", sub: sql ? "namespace serie-lab" : "namespace serie", x: 816, y: 217 },
    ], wires: [], messages: [],
  };
  function step(wire: string, from: string, to: string, label: string, detail = "", phase = "", expectedHttp?: number) {
    graph.messages.push({ connection: wire, from, to, text: t(label), detail, phase: t(phase), expectedHttp, reply: false });
  }
  function delegate(label: string, path: string) {
    step("exchange", actor, "verify", "Obtener el token de actor", "POST /oauth2/token · client_credentials", label);
    step("exchange", actor, "verify", "Canjear el token humano y el del agente", "token-exchange · " + t(label) + " · " + path);
  }
  function admin(label: string, detail: string, phase = "") { step("control","operator","vault", label, detail, phase); }
  function sqlLogin(token: string, allowed: boolean) {
    step("sql", actor, "mysql", "SELECT 1", t(allowed ? "Credencial {token} · conexión aceptada" : "Credencial {token} · conexión rechazada", { token }));
  }
  step("person","person",actor,"Iniciar la prueba con la sesión de Verify",t("Su token humano participa en el intercambio delegado."));
  if (sql) {
    const path = "database/creds/chatbot-readonly";
    delegate("JWT A", path);
    delegate("JWT B", path);
    function credential(token: string, status: number, phase = "") {
      step("api", actor, "vault", "GET " + path, t("{token} · HTTP previsto {status}", { token, status }), phase, status);
    }
    credential("JWT A", 200, "Antes de revocar");
    admin("Autenticar el AppRole del operador","POST auth/serie-registro-operador/login");
    admin("Comprobar el lease inicial A","POST sys/leases/lookup · HTTP 200");
    sqlLogin("A", true);
    credential("JWT B", 200);
    admin("Comprobar el lease inicial B","POST sys/leases/lookup · HTTP 200");
    sqlLogin("B", true);
    admin("Revocar A mediante su emisor y su jti","POST auth/token/revoke-oauth", "Revocar sólo A");
    credential("JWT A", 403, "Después de revocar");
    credential("JWT B", 200);
    admin("Esperar la retirada del lease A","POST sys/leases/lookup");
    admin("Comprobar la retirada del lease A","POST sys/leases/lookup · HTTP 400 / 404");
    admin("Comprobar que el lease B sigue activo","POST sys/leases/lookup · HTTP 200");
    sqlLogin("A", false);
    sqlLogin("B", true);
    admin("Retirar los leases restantes","POST sys/leases/revoke", "Limpieza");
  } else {
    const path = comparison?.path || (id === "rar-revelado" ? "transit/decrypt/lumen-applications" : id === "rar-transform" ? "transform/encode/lumen-dni" : "transit/encrypt/lumen-applications");
    if (comparison) {
      for (const test of comparison.cases) {
        for (const restricted of [false, true]) {
          const token = restricted ? "JWT restringido" : "JWT de control";
          const phase = t("{variante} · {token}", {variante: t(test.label), token: t(token)});
          step("exchange", actor, "verify", "Obtener el token de actor", "POST /oauth2/token · client_credentials", phase);
          step("exchange", actor, "verify", "Canjear el token humano y el del agente", "token-exchange · " + t(token) + " · " + path);
          const status = restricted && !test.allowed ? 403 : comparison.baseline_http;
          step("api", actor, "vault", t("{variante} · {token}", {variante: t(test.label), token: t(token)}), "POST " + path + " · HTTP " + status, "", status);
        }
      }
    } else {
      for (const token of ["JWT de control", "JWT restringido"]) {
        delegate(token, path);
        step("api", actor, "vault", "Enviar el mismo cuerpo a Vault", "POST " + path);
      }
    }
  }
  addWire(graph,"person",[[195,217],[332,217]],t("Sesión humana"),[264,198],[264,217]);
  addWire(graph,"exchange",[[417,170],[417,111]],"OBO",[403,144],[417,140],"end");
  addWire(graph,"api",[[502,217],[731,217]],sql ? "Database · JWT" : id === "rar-transform" ? "Transform · JWT" : "Transit · JWT",[617,198],[617,217]);
  if (sql) {
    addWire(graph,"control",[[816,111],[816,170]],"AppRole",[802,144],[816,140],"end");
    addWire(graph,"sql",[[417,264],[417,326],[535,326]],"SELECT 1",[468,309],[477,326]);
  }
  return graph;
}
