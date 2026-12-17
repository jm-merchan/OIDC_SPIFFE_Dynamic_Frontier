import { ref } from "vue";
export const routes = [
  {id:"openai-oidc", label:"OpenAI", method:"OIDC · JWT"},
  {id:"openai-spiffe", label:"OpenAI", method:"SPIFFE · JWT-SVID"},
  {id:"claude-oidc", label:"Claude", method:"OIDC · JWT"},
  {id:"claude-spiffe", label:"Claude", method:"SPIFFE · JWT-SVID"},
  {id:"xai-dynamic", label:"xAI", method:"Vault · lease"},
];
const key = "lumen.frontier";
export const current = ref(routes[0]);
export const models = ref<Record<string,string> | null>(null);
export const preview = ref(current.value);
export function show(id:string) {
  const match = routes.find(r => r.id === id);
  if (!match) return;
  preview.value = match;
  if (models.value?.[id]) choose(id);
}
export function configure(enabled:Record<string,string>) {
  models.value = enabled;
  if (!enabled[current.value.id]) {
    const first = routes.find(r => enabled[r.id]);
    if (first) choose(first.id);
  }
}
export function choose(id: string) {
  const match = routes.find(r => r.id === id);
  if (!match || (models.value && !models.value[id])) return;
  preview.value = current.value = match;
  try { sessionStorage.setItem(key, id); } catch {}
}
if (typeof window !== "undefined") {
  try { choose(sessionStorage.getItem(key) || ""); } catch {}
}
