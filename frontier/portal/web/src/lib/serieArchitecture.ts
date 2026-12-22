import { t } from "./i18n";
import { addWire, type Diagram, type DiagramNode } from "./architectureDiagram";

type Operation = "catalogo" | "bandeja" | "guardar" | "revelar";

export const operations: Record<Operation, string> = {
  catalogo: "Consultar catálogo", bandeja: "Consultar bandeja",
  guardar: "Guardar solicitud", revelar: "Revelar datos",
};

function node(id: string, name: string, sub: string, x: number, y: number): DiagramNode {
  return { id, name: t(name), icon: id, sub: t(sub), x, y };
}

export function delegated(operation: Operation): Diagram {
  const save = operation === "guardar";
  const reveal = operation === "revelar";
  const role = save ? "readwrite" : "readonly";
  const person = save ? "Alice" : reveal ? "Bob" : "Alice o Bob";
  const graph: Diagram = {
    nodes: [
      node("person", person, "Sesión del portal", 116, 256),
      node("lumen", "Lumen", "serie-agente", 371, 256),
      node("verify", "IBM Verify", "OIDC · OBO", 371, 84),
      node("vault", "Vault Enterprise", "Agent Registry", 641, 256),
      node("mysql", "MySQL", "scripting", 881, 256),
    ], messages: [], wires: [],
  };
  function step(connection: string, from: string, to: string, text: string, reply = false) {
    graph.messages.push({ connection, from, to, text: t(text), reply });
  }
  step("login", "person", "verify", "Inicio de sesión OIDC con PKCE");
  step("identity", "lumen", "verify", "Canjear el código con el verificador PKCE");
  step("identity", "verify", "lumen", "Tokens de la sesión", true);
  step("request", "person", "lumen", operations[operation]);
  step("identity", "lumen", "verify", "Obtener el token de actor con Client Credentials");
  step("identity", "lumen", "verify", "Intercambiar token humano y de actor con el RAR de la operación");
  step("identity", "verify", "lumen", "JWT delegado", true);
  step("access", "lumen", "vault", t("Solicitar {path}", { path: "database/creds/chatbot-" + role }));
  step("issue", "vault", "mysql", "Crear una cuenta SQL temporal");
  step("access", "vault", "lumen", "Credencial SQL con lease", true);

  if (save || reveal) {
    step("sql", "lumen", "mysql", save ? "Comprobar si la referencia ya existe" : "Leer el perfil cifrado y los tokens de DNI e IBAN");
    step("access", "lumen", "vault", save ? "Cifrar el perfil con Transit" : "Descifrar el perfil con Transit");
    step("access", "lumen", "vault", save ? "Codificar DNI e IBAN con Transform" : "Recuperar DNI e IBAN con Transform");
    if (save) step("sql", "lumen", "mysql", "Insertar la solicitud protegida en energy_applications");
    step("request", "lumen", "person", save ? "Mostrar la referencia de la solicitud" : "Mostrar los datos en el formulario", true);
  } else {
    step("sql", "lumen", "mysql", operation === "catalogo" ? "Consultar los planes y precios en energy_plans" : "Leer referencias, tarifas, estados y pistas enmascaradas");
    step("request", "lumen", "person", operation === "catalogo" ? "Mostrar la tabla de tarifas" : "Mostrar las solicitudes enmascaradas", true);
  }
  // Coordinates use the same five-actor layout as the original Lumen architecture map.
  addWire(graph, "login", [[116,209],[116,84],[286,84]], "PKCE", [201,68], [201,84]);
  addWire(graph, "identity", [[371,209],[371,131]], "OIDC · OBO", [357,175], [371,171], "end");
  addWire(graph, "request", [[201,256],[286,256]], t("Petición"), [243,241], [243,256]);
  addWire(graph, "access", [[456,256],[556,256]], "JWT OBO", [506,241], [506,256]);
  addWire(graph, "issue", [[726,256],[796,256]], "lease", [761,241], [761,256]);
  addWire(graph, "sql", [[371,303],[371,344],[881,344],[881,303]], save ? "SELECT · INSERT" : "SELECT", [626,332], [626,344]);
  graph.wires.sort((a, b) => a.step - b.step);
  return graph;
}

export function revocation(route: {id:string; label:string; method:string}, revoke: boolean): Diagram {
  const [provider, mode] = route.id.split("-");
  const role = "serie-llm-" + provider;
  const lease = provider === "xai";
  const path = lease ? "GET xai/creds/lumen" : mode === "oidc" ? "GET identity/oidc/token/" + role : "POST spiffe/role/" + role + "/mintjwt";
  const g: Diagram = { nodes: [
    node("operator", "Operador del portal", "AppRole", 145, 75),
    node("vault", "Vault Enterprise", "Agent Registry · serie", 490, 75),
    node("verify", "IBM Verify", "Client credentials", 145, 250),
    node("lumen", "Lumen", role, 490, 250),
    node(provider, route.label, route.method, 840, 250),
  ], messages: [], wires: [] };
  function step(connection: string, from: string, to: string, text: string, detail = "") {
    g.messages.push({ connection, from, to, text: t(text), detail, reply: false });
  }
  step("admin","operator","vault","Autenticar al operador","POST auth/serie-llm-lab/login");
  step("grant","lumen","verify","Solicitar el JWT del agente","client_credentials · authorization_details");
  step("mint","lumen","vault","Solicitar la credencial",path);
  if (!lease) step("llm","lumen",provider,"Intercambiar la identidad por un token de acceso",route.method);
  step("llm","lumen",provider,"Turno 1","Luz Noche");
  if (revoke) step("admin","operator","vault","Revocar el token OAuth","POST auth/token/revoke-oauth");
  else step("admin","operator","vault","Desregistrar el agente","DELETE agent-registry/registration/display-name/" + role);
  step("mint","lumen","vault","Nueva emisión con el mismo JWT",path);
  if (lease) step("admin","operator","vault","Consultar el lease original","POST sys/leases/lookup");
  step("llm","lumen",provider,"Turno 2 con la misma credencial",t("¿Qué tarifa elegí?"));
  if (!revoke) step("admin","operator","vault","Restaurar el registro","POST agent-registry/register");
  if (lease) step("admin","operator","vault","Limpiar el lease de la prueba","POST sys/leases/revoke");
  addWire(g,"admin",[[230,75],[405,75]],revoke ? "revoke-oauth" : "Agent Registry",[318,56],[318,75]);
  addWire(g,"grant",[[405,250],[230,250]],"OAuth 2.0",[318,231],[318,250]);
  addWire(g,"mint",[[490,203],[490,122]],"JWT · RAR",[474,166],[490,161],"end");
  addWire(g,"llm",[[575,250],[755,250]],lease ? t("Clave dinámica") : t("Bearer temporal"),[665,231],[665,250]);
  return g;
}

export function inference(route: {id:string; label:string; method:string}): Diagram {
  const [provider, mode] = route.id.split("-");
  const lease = provider === "xai";
  const role = "serie-llm-" + provider;
  const path = lease ? "GET xai/creds/lumen" : mode === "oidc" ? "GET identity/oidc/token/" + role : "POST spiffe/role/" + role + "/mintjwt";
  const graph: Diagram = {
    nodes: [
      node("person", "Alice o Bob", "Chat de Lumen", 110, 251),
      node("lumen", "Lumen", role, 432, 251),
      node("langsmith", "LangSmith", "Trace ID · runs", 110, 75),
      node("verify", "IBM Verify", "Client credentials", 432, 75),
      node("vault", "Vault Enterprise", lease ? "xAI secrets engine" : "Agent Registry", 856, 75),
      node(provider, route.label, lease ? "API de inferencia" : "OAuth · API", 856, 251),
    ], wires: [], messages: [],
  };
  function step(connection:string, from:string, to:string, text:string, reply=false) {
    graph.messages.push({connection, from, to, text:t(text), reply});
  }
  step("request","person","lumen","Enviar una consulta al chat");
  function identity(classifier:boolean) {
  const grant = classifier ? path.replace(role, role + "-classifier").replace("creds/lumen","creds/lumen-classifier") : path;
  step("grant","lumen","verify",(classifier ? t("Clasificador") : "Deep Agent") + " · RAR · " + grant);
  step("grant","verify","lumen","JWT · vault:path_access",true);
  step("issue","lumen","vault",grant);
  step("issue","vault","lumen",lease ? "Clave dinámica y lease de 5 min" : route.method,true);
  if (!lease) {
    step("issue","lumen","vault","Verificar firma, emisor, sujeto y audiencia con JWKS");
    step("exchange","lumen",provider,provider === "openai" ? "POST /oauth/token · token exchange" : "POST /v1/oauth/token · JWT bearer");
    step("exchange",provider,"lumen","Bearer temporal",true);
  }
  }
  identity(true);
  step("llm","lumen",provider,"Clasificar la intención con el esquema de ámbito");
  step("llm",provider,"lumen","Devolver las intenciones identificadas",true);
  identity(false);
  step("llm","lumen",provider,"Para una consulta admitida, habilitar las herramientas de ese turno");
  step("llm",provider,"lumen","Devolver la respuesta de ayuda o la llamada a la herramienta",true);
  step("trace","lumen","langsmith","Exportar la pregunta, la respuesta final y los tiempos del turno");
  addWire(graph,"trace",[[363,204],[363,147],[110,147],[110,122]],"Trace ID",[230,132],[230,147]);
  addWire(graph,"request",[[195,251],[347,251]],t("Pregunta"),[271,233],[271,251]);
  addWire(graph,"grant",[[432,204],[432,122]],"JWT · RAR",[416,168],[432,163],"end");
  addWire(graph,"issue",[[502,204],[502,162],[856,162],[856,122]],route.method,[676,145],[676,162]);
  addWire(graph,"exchange",[[517,231],[771,231]],"OAuth 2.0",[644,214],[644,231]);
  addWire(graph,"llm",[[517,278],[771,278]],lease ? t("Clave dinámica") : t("Bearer temporal"),[644,308],[644,278]);
  return graph;
}

export function storage(): Diagram {
  const graph: Diagram = {
    nodes: [node("mysql", "MySQL Enterprise", "keyring_okv", 265, 180), node("vault", "Vault Enterprise", "KMIP · scope mysql", 725, 180)],
    wires: [], messages: [
      { connection: "kmip", from: "mysql", to: "vault", text: t("Autenticar el llavero con su certificado de cliente"), reply: false },
      { connection: "kmip", from: "mysql", to: "vault", text: t("Gestionar las claves de cifrado en el scope mysql"), reply: false },
      { connection: "kmip", from: "vault", to: "mysql", text: t("Proporcionar el material de clave al llavero de MySQL"), reply: true },
    ],
  };
  addWire(graph, "kmip", [[350,180],[640,180]], "KMIP · mTLS", [495,163], [495,180]);
  return graph;
}
