// S0 spike Worker. Stores and returns opaque blobs. No crypto, no analysis, no plaintext.
//   POST /v1/put  {id, iv, ct}   GET /v1/get?id=...      both need  Authorization: Bearer <TOKEN>
const MAX_BYTES = 64 * 1024;
const ID_RE = /^[A-Za-z0-9._-]{1,64}$/;
const HEADERS = {
  "content-type": "application/json",
  "cache-control": "no-store",
  "content-security-policy": "default-src 'none'",
  "x-content-type-options": "nosniff",
};
const reply = (status, obj) => new Response(JSON.stringify(obj), { status, headers: HEADERS });

function sameToken(a, b) { // length-independent loop; no early exit on the first wrong character
  let diff = a.length ^ b.length;
  for (let i = 0; i < Math.max(a.length, b.length); i++) diff |= (a.charCodeAt(i) || 0) ^ (b.charCodeAt(i) || 0);
  return diff === 0;
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (!url.pathname.startsWith("/v1/")) return env.ASSETS.fetch(request);
    const auth = request.headers.get("authorization") || "";
    if (!env.TOKEN || !auth.startsWith("Bearer ") || !sameToken(auth.slice(7), env.TOKEN)) return reply(401, { error: "unauthorized" });

    if (url.pathname === "/v1/put" && request.method === "POST") {
      const text = await request.text();
      if (text.length > MAX_BYTES) return reply(413, { error: "too large" });
      let m;
      try { m = JSON.parse(text); } catch { return reply(400, { error: "bad json" }); }
      if (!m || !ID_RE.test(m.id || "") || typeof m.iv !== "string" || typeof m.ct !== "string") return reply(400, { error: "bad record" });
      await env.DB.prepare("INSERT INTO blob (id, body, updated_at) VALUES (?1, ?2, ?3) ON CONFLICT(id) DO UPDATE SET body=?2, updated_at=?3")
        .bind(m.id, JSON.stringify({ iv: m.iv, ct: m.ct }), Date.now()).run();
      return reply(200, { ok: true });
    }
    if (url.pathname === "/v1/get" && request.method === "GET") {
      const id = url.searchParams.get("id") || "";
      if (!ID_RE.test(id)) return reply(400, { error: "bad id" });
      const row = await env.DB.prepare("SELECT body, updated_at FROM blob WHERE id = ?1").bind(id).first();
      if (!row) return reply(404, { error: "not found" });
      return reply(200, { ...JSON.parse(row.body), updated_at: row.updated_at });
    }
    return reply(404, { error: "not found" });
  },
};
