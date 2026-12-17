import assert from "node:assert/strict";
import { test } from "node:test";
import { inspectDenial } from "../src/components/trace/tokenAudit.ts";

function fixture() {
  const issuer = "https://issuer.example/oauth2";
  const claims = {iss: issuer, jti: "token-a", exp: 1800000100};
  const revokeBody = {issuer, unique_id: "token-a", exp: 100};
  const revoke = {id: "revoke", target: "vault", namespace: "serie-lab", vault_path: "auth/token/revoke-oauth", has_evidence: true, http_status: 200};
  const denied = {...revoke, id: "denied", vault_path: "kv/data/permitido", http_status: 403};
  const trace = {traceId: "trace", calls: [revoke, denied]};
  function pair(id, seconds, error) {
    const time = new Date(seconds * 1000).toISOString();
    return {status: "found", events: ["request", "response"].map(type => ({
      request_id: id, type, time, operation: id === "revoke" ? "update" : "read", error,
      policy_results: {allowed: error ? null : true},
    }))};
  }
  const deniedAudit = pair("denied", 1800000001, "permission denied");
  const revokeAudit = pair("revoke", 1800000000, "");
  const endpoints = {
    "denied/audit": deniedAudit, "revoke/audit": revokeAudit,
    "denied/evidence": {http: {request: {headers: {"X-Vault-Token": "sha256:fingerprint"}}},
      tokens: [{location: "request.headers.X-Vault-Token", sha256: "fingerprint", claims}]},
    "revoke/evidence": {http: {request: {body: revokeBody}, response: {status: 200}}},
  };
  const inspect = () => inspectDenial(trace, denied, new AbortController().signal, async path => {
    const evidence = endpoints[path.split("/").slice(-2).join("/")];
    assert.ok(evidence, path);
    return evidence;
  });
  return {trace, denied, revoke, deniedAudit, revokeAudit, revokeBody, claims, inspect};
}

test("generic denial plus an earlier audited revocation of this issuer and token", async () => {
  const finding = await fixture().inspect();
  assert.equal(finding.kind, "revoked");
  assert.equal(finding.step, 1);
  assert.equal(finding.revokeId, "revoke");
  assert.equal(finding.deniedId, "denied");
});
for (const [label, change] of [
  ["another token", f => { f.claims.jti = "token-b"; }],
  ["another issuer", f => { f.revokeBody.issuer += "/other"; }],
  ["redacted identities", f => { f.revokeBody.unique_id = f.claims.jti = "[redacted]"; }],
  ["another namespace", f => { f.revoke.namespace = "serie"; }],
  ["later revocation", f => { f.trace.calls.reverse(); }],
  ["later native timestamp", f => { f.revokeAudit.events[1].time = new Date(1800000002000).toISOString(); }],
  ["expired token", f => { f.claims.exp = 1800000000; }],
  ["expired revocation window", f => { f.revokeBody.exp = 1; }],
  ["rejected revocation", f => { f.revoke.http_status = 403; }],
  ["audit records an error during revocation", f => { f.revokeAudit.events[1].error = "invalid request"; }],
]) {
  test("does not attribute revocation for " + label, async () => {
    const f = fixture(); change(f);
    assert.equal((await f.inspect()).kind, "unspecified");
  });
}
test("a missing audit pair leaves the cause unconfirmed", async () => {
  const f = fixture(); f.revokeAudit.events.pop();
  assert.equal((await f.inspect()).kind, "unavailable");
});
test("invalid token is reported when Vault says so without a matching revocation", async () => {
  const f = fixture(); f.deniedAudit.events[0].error = "invalid token"; f.claims.jti = "token-b";
  assert.equal((await f.inspect()).kind, "invalid");
});
test("a specific Vault policy denial takes precedence", async () => {
  const f = fixture(); f.deniedAudit.events[0].error = "CEILING_POLICY_DENIED";
  assert.deepEqual(await f.inspect(), {kind: "reason", error: "CEILING_POLICY_DENIED"});
});
