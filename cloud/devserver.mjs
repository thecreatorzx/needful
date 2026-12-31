// Local stand-in for the Cloudflare address: the REAL Worker code and SQL (Node's built-in SQLite), with the phone app files.
// For tests and for trying the phone app on this machine only. It listens on 127.0.0.1 and holds data in memory.
//   node devserver.mjs [port]   (the tokens below are throwaway values for local use)
import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { makeD1 } from "./d1shim.mjs";
import worker from "./worker/index.js";

export const TOKEN = "dev-owner-token-0123456789abcdef",
  LIBRARY_TOKEN = "dev-routine-token-0123456789abcdef";
const APP = new URL("./app/", import.meta.url).pathname;
const TYPES = {
  ".html": "text/html",
  ".js": "text/javascript",
  ".css": "text/css",
  ".png": "image/png",
  ".woff2": "font/woff2",
  ".svg": "image/svg+xml",
  ".wav": "audio/wav",
  ".txt": "text/plain",
  ".webmanifest": "application/manifest+json",
};
const headers = Object.fromEntries(
  fs
    .readFileSync(path.join(APP, "_headers"), "utf8")
    .split("\n")
    .filter((l) => /^\s+\S+: /.test(l))
    .map((l) =>
      l
        .trim()
        .split(/: (.*)/s)
        .slice(0, 2),
    ),
);

export function start(port = 0) {
  const env = { DB: makeD1(), TOKEN, LIBRARY_TOKEN };
  env.ASSETS = {
    fetch: async (req) => {
      let p = new URL(req.url).pathname;
      if (p === "/") p = "/index.html";
      const f = path.normalize(path.join(APP, p));
      if (!f.startsWith(APP) || p.includes("_headers") || !fs.existsSync(f) || fs.statSync(f).isDirectory())
        return new Response("not found", { status: 404 });
      return new Response(fs.readFileSync(f), {
        headers: { "content-type": TYPES[path.extname(f)] || "application/octet-stream", ...headers },
      });
    },
  };
  const srv = http.createServer(async (rq, rs) => {
    const chunks = [];
    for await (const c of rq) chunks.push(c);
    const body = chunks.length ? Buffer.concat(chunks) : undefined;
    const r = await worker.fetch(
      new Request(`http://${rq.headers.host}${rq.url}`, {
        method: rq.method,
        headers: rq.headers,
        body: ["GET", "HEAD"].includes(rq.method) ? undefined : body,
      }),
      env,
    );
    rs.writeHead(r.status, Object.fromEntries(r.headers));
    rs.end(Buffer.from(await r.arrayBuffer()));
  });
  return new Promise((res) =>
    srv.listen(port, "127.0.0.1", () => res({ srv, port: srv.address().port, env, close: () => srv.close() })),
  );
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const s = await start(Number(process.argv[2] || 8799));
  console.log(`dev cloud on http://127.0.0.1:${s.port}  owner token: ${TOKEN}`);
}
