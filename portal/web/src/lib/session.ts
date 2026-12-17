// One session lookup per page, shared by the header and every island.
import { api, type SessionInfo } from "./api";

import { ref } from "vue";

export const chatProvider = ref("");

let pending: Promise<SessionInfo> | undefined;

export function loadSession(force = false): Promise<SessionInfo> {
  if (!pending || force) pending = api.get("/api/session");
  return pending!;
}

export async function logout() {
  try { await api.post("/api/logout"); } finally { location.href = "/auth/login"; }
}

/** Tell the live call flow that an operation started or ended, so it polls at once instead of on its idle tick. */
export function notifyActivity() {
  window.dispatchEvent(new CustomEvent("lumen:activity"));
}
