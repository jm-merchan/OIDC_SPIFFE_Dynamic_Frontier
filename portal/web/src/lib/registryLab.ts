import { addWire, type Diagram, type DiagramNode } from "./architectureDiagram";
import { t } from "./i18n";

export const registryCases = {
  "registro-deshabilitar": {
    title: "Deshabilitar el lector delegado",
    goal: "Comprueba si Vault vuelve a evaluar el estado de la entidad del lector en cada petición.",
    expected: ["La credencial de lectura se emite con el lector activo (200).", "Tras deshabilitarlo, Vault rechaza tanto el JWT inicial como una nueva delegación (403).", "Al reactivar el lector, el JWT inicial vuelve a obtener la credencial (200)."],
  },
  "registro-baja": {
    title: "Dar de baja el registro",
    goal: "Retira la inscripción de serie-lab-lector en Agent Registry y comprueba qué sucede con su delegación.",
    expected: ["El lector registrado obtiene la credencial SQL de lectura (200).", "Con el agente fuera del registro, el JWT inicial y el recién emitido reciben 400.", "Restaurar el registro permite reutilizar el JWT inicial (200)."],
  },
  "registro-escalada": {
    title: "Solicitar credenciales de escritura",
    goal: "El lector pide a Vault una credencial SQL de escritura. Compara el efecto de ampliar el RAR con el límite que impone el techo.",
    expected: ["El RAR de lectura permite solicitar la credencial SQL de lectura (200).", "Presentar ese JWT en la ruta de escritura devuelve 403.", "Un nuevo RAR para escritura sigue recibiendo 403. El techo del lector sólo permite la ruta de lectura."],
  },
  "registro-cruzadas": {
    title: "Cruzar identidades",
    goal: "Compara qué credencial puede solicitar cada agente y cuándo hace falta la identidad de la persona de la sesión.",
    expected: ["El agente autónomo y el lector sin persona reciben 403 al solicitar credenciales SQL de lectura.", "El agente autónomo puede leer su propio marcador KV (200).", "El lector delegado por la persona obtiene la credencial SQL de lectura (200)."],
  },
  "registro-techo": {
    title: "Recortar el techo del lector",
    goal: "Retira del techo la política que concede la ruta de lectura y comprueba cuándo cambia la decisión de Vault.",
    expected: ["El lector obtiene la credencial SQL con el techo completo (200).", "Con el techo recortado, tanto el JWT inicial como una nueva delegación reciben 403.", "Con el techo restaurado, el JWT inicial vuelve a funcionar (200)."],
  },
} as const;

export type RegistryCase = keyof typeof registryCases;
export function isRegistryCase(id: string): id is RegistryCase {
  return Object.hasOwn(registryCases, id);
}

const RO = "database/creds/chatbot-readonly";
const RW = "database/creds/chatbot-readwrite";
const KV = "kv/data/permitido";

function node(id: string, name: string, icon: string, sub: string, x: number, y: number): DiagramNode {
  return { id, name: t(name), icon, sub: t(sub), x, y };
}

export function registryGraph(id: RegistryCase, person: string): Diagram {
  const crossed = id === "registro-cruzadas";
  const changing = !crossed && id !== "registro-escalada";
  const graph: Diagram = {
    nodes: [
      node("person", person || "Alice o Bob", "person", "Sesión de Verify", 125, 232),
      node("reader", "Lector delegado", "lumen", "serie-lab-lector", 451, 232),
      node("verify", "IBM Verify", "verify", "OAuth 2.0 · STS", 451, 64),
      ...(changing ? [node("operator", "Operador del portal", "operator", "AppRole", 819, 64)] : []),
      ...(crossed ? [node("agent", "Agente autónomo", "lumen", "serie-lab-agente", 819, 64)] : []),
      node("vault", "Vault Enterprise", "vault", "namespace serie-lab", 819, 232),
    ], messages: [], wires: [],
  };
  function step(connection: string, from: string, to: string, text: string, detail: string, phase = "", expectedHttp?: number) {
    graph.messages.push({ connection, from, to, text: t(text), detail, phase: t(phase), expectedHttp, reply: false });
  }
  function delegate(jwt: string, path: string, phase: string) {
    step("exchange", "reader", "verify", "Obtener el token de actor del lector", "POST /oauth2/token · client_credentials", phase);
    step("exchange", "reader", "verify", "Canjear el token humano y el del lector", t("token-exchange · JWT {jwt} · RAR read sobre {path}", { jwt, path }));
  }
  function solo(who: "agent" | "reader", target: string, phase: string) {
    step(who === "agent" ? "own-token" : "exchange", who, "verify", "Solicitar un JWT sin persona",
      "client_credentials · RAR read · " + target, phase);
  }
  function access(who: "agent" | "reader", path: string, token: string, http: number, phase = "") {
    step(who === "agent" ? "autonomous" : "delegated", who, "vault", "GET " + path,
      t("{token} · HTTP previsto {status}", { token: t(token), status: http }), phase, http);
  }
  function admin(text: string, path: string, phase = "") {
    step("control", "operator", "vault", text, path, phase);
  }

  step("person", "person", "reader", "Iniciar la prueba con la sesión de Verify", t("Su token humano participa en el intercambio delegado."));
  if (crossed) {
    solo("agent", RO, "Autónomo frente a Database");
    access("agent", RO, "JWT del autónomo para Database", 403);
    solo("reader", RO, "Lector sin persona");
    access("reader", RO, "JWT del lector sin persona", 403);
    solo("agent", KV, "Control del agente autónomo");
    access("agent", KV, "JWT del autónomo para KV", 200);
    delegate("OBO", RO, "Control del lector con persona");
    access("reader", RO, "JWT delegado", 200);
  } else {
    const entity = "identity/entity/name/serie-lab-lector";
    const registration = "agent-registry/registration/display-name/serie-lab-lector";
    if (changing) {
      admin("Autenticar el AppRole del operador", "POST auth/serie-registro-operador/login", "Operación de control");
      admin("Comprobar la entidad del lector", "GET " + entity);
      admin("Leer el registro del lector", "GET " + registration);
    }
    delegate("A", RO, "Delegación inicial");
    access("reader", RO, "JWT A", 200);
    if (id === "registro-escalada") {
      access("reader", RW, "JWT A", 403, "Mismo token en otra ruta");
      delegate("B", RW, "Delegación que pide la ruta de escritura");
      access("reader", RW, "JWT B", 403);
    } else {
      if (id === "registro-deshabilitar") {
        admin("Deshabilitar la entidad del lector", "POST " + entity + " · disabled=true");
      } else if (id === "registro-baja") {
        admin("Eliminar la inscripción del lector", "DELETE " + registration);
      } else {
        admin("Retirar del techo la política de lectura", "POST agent-registry/register · ceiling_policies");
      }
      const denied = id === "registro-baja" ? 400 : 403;
      access("reader", RO, "JWT A", denied, "Lectura con la configuración modificada");
      delegate("B", RO, "Nueva delegación durante el cambio");
      access("reader", RO, "JWT B", denied);
      admin("Comprobar el lector que se restaura", "GET " + entity, "Restauración");
      if (id === "registro-deshabilitar") {
        admin("Reactivar la entidad del lector", "POST " + entity + " · disabled=false");
      }
      admin("Comprobar el registro del lector", "GET " + registration);
      if (id !== "registro-deshabilitar") {
        admin(id === "registro-baja" ? "Volver a inscribir el lector" : "Restaurar el techo original",
          "POST agent-registry/register");
      }
      admin("Verificar el registro restaurado", "GET " + registration);
      admin("Verificar la entidad restaurada", "GET " + entity);
      access("reader", RO, "JWT A", 200, "Control final con el token inicial");
    }
  }

  addWire(graph, "person", [[210,232],[366,232]], t("Sesión humana"), [288,213], [288,232]);
  addWire(graph, "exchange", [[451,185],[451,111]], crossed ? t("Tokens del lector") : "OBO", [437,152], [451,147], "end");
  addWire(graph, "delegated", [[536,232],[734,232]], "Database · JWT", [635,213], [635,232]);
  if (crossed) {
    addWire(graph, "own-token", [[734,64],[536,64]], "client_credentials", [635,46], [635,64]);
    addWire(graph, "autonomous", [[819,111],[819,185]], "Database · KV", [805,152], [819,147], "end");
  }
  if (changing) addWire(graph, "control", [[819,111],[819,185]], "AppRole", [805,152], [819,147], "end");
  graph.wires.sort((a, b) => a.step - b.step);
  return graph;
}
