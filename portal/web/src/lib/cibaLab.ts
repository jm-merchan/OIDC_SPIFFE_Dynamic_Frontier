import { addWire, type Diagram } from "./architectureDiagram";
import { t } from "./i18n";

export function cibaGraph(status?: string): Diagram {
  const pending = status === "pending";
  const stopped = ["denied", "expired", "changed"].includes(status || "");
  const showVault = !pending && !stopped;
  const g: Diagram = {nodes:[
    {id:"alice",name:"Alice",icon:"person",sub:"Writer",x:112,y:215},
    {id:"lumen",name:"Lumen",icon:"lumen",sub:"serie-ciba",x:424,y:215},
    {id:"verify",name:"IBM Verify",icon:"verify",sub:"CIBA · poll",x:424,y:65},
    {id:"validator",name:t("Validador"),icon:"person",sub:"IBMid",x:812,y:65},
    ...(showVault ? [{id:"vault",name:"Vault Enterprise",icon:"vault",sub:"Agent Registry",x:812,y:215}] : []),
  ],wires:[],messages:[]};
  function step(connection:string,from:string,to:string,label:string,detail:string,reply=false) {
    g.messages.push({connection,from,to,text:t(label),detail:t(detail),reply});
  }
  step("draft","alice","lumen","Elegir el borrador","Lumen comprueba el propietario y calcula la huella.");
  step("ciba","lumen","verify","Solicitar aprobación al Validador","POST /oauth2/ciba");
  step("email","verify","validator","Enviar el reto por correo","binding_message");
  if (!pending && status !== "expired") {
    const decision = status === "denied" ? "Rechazar la petición" : status === "approved" || status === "changed" ? "Aprobar la petición" : "Aprobar o rechazar";
    step("email","validator","verify",decision,"Comparar la referencia.",true);
  }
  step("ciba","lumen","verify","Consultar la decisión en Verify","POST /oauth2/token");
  if (status !== "expired") {
    step("ciba","verify","lumen",pending ? "Pendiente de Verify" : "Recibir la decisión",
      pending ? "authorization_pending" : status === "denied" ? "access_denied" : "El rechazo o la caducidad cierran el flujo.",true);
  }
  if (showVault) step("issue","lumen","vault","Tras la aprobación, emitir la credencial SQL","GET /v1/database/creds/serie-aprobacion");
  addWire(g,"draft",[[197,215],[339,215]],t("Borrador"),[268,197],[268,215]);
  addWire(g,"ciba",[[424,168],[424,112]],"CIBA",[410,139],[424,139],"end");
  addWire(g,"email",[[509,65],[727,65]],t("Aprobación"),[617,46],[617,65]);
  addWire(g,"issue",[[509,215],[727,215]],"JWT · RAR",[617,197],[617,215]);
  return g;
}
