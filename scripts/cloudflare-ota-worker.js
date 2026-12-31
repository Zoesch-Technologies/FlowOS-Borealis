export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (request.method !== "GET" && request.method !== "HEAD") {
      return new Response("Method Not Allowed", { status: 405 });
    }
    if (url.pathname === "/health" || url.pathname === "/") {
      return new Response(JSON.stringify({ ok: true, service: "borealis-ota", http: true }), {
        status: 200,
        headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
      });
    }
    const key = url.pathname.replace(/^\/+/, "");
    if (!key || key.includes("..")) {
      return new Response("Not Found", { status: 404 });
    }
    const obj = await env.OTA_BUCKET.get(key);
    if (!obj) {
      return new Response("Not Found", { status: 404 });
    }
    const headers = new Headers();
    obj.writeHttpMetadata(headers);
    headers.set("Content-Length", String(obj.size));
    headers.set("ETag", obj.httpEtag);
    if (key === "manifest.json") {
      headers.set("Content-Type", "application/json");
      headers.set("Cache-Control", "no-store");
    } else if (key.endsWith(".img")) {
      headers.set("Content-Type", "application/octet-stream");
      headers.set("Cache-Control", "public, max-age=300");
    }
    if (request.method === "HEAD") {
      return new Response(null, { status: 200, headers });
    }
    return new Response(obj.body, { status: 200, headers });
  },
};
