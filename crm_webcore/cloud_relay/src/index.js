/**
 * WebCore WhatsApp Relay: always-on inbox buffering for a locally hosted CRM.
 * Bind D1 as DB. Secrets: META_APP_SECRET, META_VERIFY_TOKEN,
 * WEBHOOK_SYNC_TOKEN. Optional: META_ACCESS_TOKEN, META_PHONE_NUMBER_ID,
 * AUTO_REPLY_TEXT, META_GRAPH_VERSION.
 */
const encoder = new TextEncoder();
const reply = (data, status = 200) => Response.json(data, { status, headers: { "Cache-Control": "no-store" } });

function hexToBytes(s) {
  if (!/^[0-9a-f]{64}$/i.test(s || "")) return null;
  return new Uint8Array(s.match(/.{2}/g).map(v => parseInt(v, 16)));
}
async function authenticateMeta(request, body, secret) {
  const raw = request.headers.get("X-Hub-Signature-256") || "";
  const supplied = raw.startsWith("sha256=") ? hexToBytes(raw.slice(7)) : null;
  if (!secret || !supplied) return false;
  const key = await crypto.subtle.importKey("raw", encoder.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["verify"]);
  return crypto.subtle.verify("HMAC", key, supplied, body);
}
async function hashBody(body) {
  const digest = await crypto.subtle.digest("SHA-256", body);
  return Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, "0")).join("");
}
function isAllowed(req, env) {
  const auth = req.headers.get("Authorization") || "";
  return Boolean(env.WEBHOOK_SYNC_TOKEN && auth === "Bearer " + env.WEBHOOK_SYNC_TOKEN);
}
async function replyToFirstInbound(data, env) {
  if (!env.AUTO_REPLY_TEXT || !env.META_ACCESS_TOKEN || !env.META_PHONE_NUMBER_ID) return;
  for (const entry of data.entry || []) {
    for (const change of entry.changes || []) {
      const value = change.value || {};
      for (const message of value.messages || []) {
        if (!["text", "button", "interactive"].includes(message.type)) continue;
        const phone = String(message.from || "").replace(/\D/g, "");
        if (!/^\d{12,15}$/.test(phone)) continue;
        const content = String(message.text?.body || message.button?.text || "");
        if (/^\s*(parar|sair|stop|cancelar)\s*[.!]?\s*$/i.test(content)) continue;
        const now = Math.floor(Date.now() / 1000);
        // Atomic reservation: one automatic acknowledgment per phone per 24h.
        const reserved = await env.DB.prepare(
          "INSERT INTO auto_replies(phone,last_at) VALUES(?,?) " +
          "ON CONFLICT(phone) DO UPDATE SET last_at=excluded.last_at " +
          "WHERE auto_replies.last_at < ? RETURNING phone"
        ).bind(phone, now, now - 86400).first();
        if (!reserved) continue;
        const version = env.META_GRAPH_VERSION || "v23.0";
        const response = await fetch(
          "https://graph.facebook.com/" + version + "/" + env.META_PHONE_NUMBER_ID + "/messages",
          {
            method: "POST",
            headers: { Authorization: "Bearer " + env.META_ACCESS_TOKEN, "Content-Type": "application/json" },
            body: JSON.stringify({
              messaging_product: "whatsapp", to: phone, type: "text",
              text: { preview_url: false, body: env.AUTO_REPLY_TEXT }
            })
          }
        );
        if (!response.ok) console.error("Auto reply failed with HTTP " + response.status);
      }
    }
  }
}
export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (url.pathname === "/healthz") return reply({ ok: true, service: "webcore-relay" });
    if (url.pathname === "/webhook/whatsapp" && request.method === "GET") {
      const expected = env.META_VERIFY_TOKEN || "";
      if (url.searchParams.get("hub.mode") === "subscribe" && expected &&
          url.searchParams.get("hub.verify_token") === expected) {
        return new Response(url.searchParams.get("hub.challenge") || "", { status: 200 });
      }
      return reply({ error: "forbidden" }, 403);
    }
    if (url.pathname === "/webhook/whatsapp" && request.method === "POST") {
      const body = await request.arrayBuffer();
      if (body.byteLength > 1024 * 1024) return reply({ error: "payload too large" }, 413);
      if (!(await authenticateMeta(request, body, env.META_APP_SECRET))) {
        return reply({ error: "signature invalid" }, 403);
      }
      let data;
      try { data = JSON.parse(new TextDecoder().decode(body)); }
      catch { return reply({ error: "invalid JSON" }, 400); }
      const digest = await hashBody(body);
      try {
        // Commit BEFORE acknowledging to Meta.
        await env.DB.prepare("INSERT OR IGNORE INTO incoming_events(body_sha256,payload,created_at) VALUES(?,?,?)")
          .bind(digest, JSON.stringify(data), new Date().toISOString()).run();
      } catch (error) {
        console.error("Relay database write failed");
        return reply({ error: "storage unavailable" }, 503);
      }
      ctx.waitUntil(replyToFirstInbound(data, env).catch(() => console.error("Auto-reply encountered an error")));
      return reply({ ok: true });
    }
    if (url.pathname === "/pull" && request.method === "GET") {
      if (!isAllowed(request, env)) return reply({ error: "unauthorized" }, 401);
      const rows = await env.DB.prepare("SELECT id,payload,created_at FROM incoming_events WHERE acknowledged_at IS NULL ORDER BY id ASC LIMIT 100").all();
      return reply({ events: rows.results || [] });
    }
    if (url.pathname === "/ack" && request.method === "POST") {
      if (!isAllowed(request, env)) return reply({ error: "unauthorized" }, 401);
      const data = await request.json().catch(() => null);
      const ids = [...new Set((Array.isArray(data?.ids) ? data.ids : []).filter(x => Number.isSafeInteger(x) && x > 0))].slice(0, 100);
      if (!ids.length) return reply({ error: "no IDs" }, 400);
      await env.DB.prepare("UPDATE incoming_events SET acknowledged_at=? WHERE id IN (" + ids.map(() => "?").join(",") + ")")
        .bind(new Date().toISOString(), ...ids).run();
      return reply({ ok: true, count: ids.length });
    }
    return reply({ error: "not found" }, 404);
  }
};
