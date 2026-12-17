// Zero-dependency Node.js loopback streaming HTTPS relay for Google Gemini API.
// Uses the same Node.js TLS stack as VSCodium (honoring NODE_EXTRA_CA_CERTS)
// so Cline CLI/TUI and Dev Hub work reliably alongside antivirus HTTPS inspection.
"use strict";

const http = require("node:http");
const https = require("node:https");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");

const UPSTREAM_HOST = "generativelanguage.googleapis.com";
const UPSTREAM_PORT = 443;
const HOP = new Set([
  "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
  "te", "trailers", "transfer-encoding", "upgrade", "host", "accept-encoding",
]);

function cleanupBaseUrl() {
  const base = path.join(os.homedir(), ".cline", "data");
  for (const [rel, fn] of [
    [path.join("settings", "providers.json"), (d) => {
      const st = d && d.providers && d.providers.gemini && d.providers.gemini.settings;
      if (st && typeof st.baseUrl === "string" && st.baseUrl.startsWith("http://127.0.0.1:")) {
        delete st.baseUrl;
        return true;
      }
      return false;
    }],
    ["globalState.json", (d) => {
      if (d && typeof d.geminiBaseUrl === "string" && d.geminiBaseUrl.startsWith("http://127.0.0.1:")) {
        delete d.geminiBaseUrl;
        return true;
      }
      return false;
    }],
  ]) {
    try {
      const p = path.join(base, rel);
      if (!fs.existsSync(p)) continue;
      const obj = JSON.parse(fs.readFileSync(p, "utf8"));
      if (fn(obj)) fs.writeFileSync(p, JSON.stringify(obj, null, 2), "utf8");
    } catch {}
  }
}

const server = http.createServer((req, res) => {
  const chunks = [];
  req.on("data", (c) => chunks.push(c));
  req.on("end", () => {
    const body = Buffer.concat(chunks);
    let reqPath = req.url || "/";
    if (!reqPath.startsWith("/")) reqPath = "/" + reqPath;
    if (!/^\/v1(beta)?(\/|$)/.test(reqPath)) reqPath = "/v1beta" + reqPath;

    const fwdHeaders = {};
    for (const [k, v] of Object.entries(req.headers)) {
      if (!HOP.has(k.toLowerCase()) && v !== undefined) fwdHeaders[k] = v;
    }
    fwdHeaders.host = UPSTREAM_HOST;
    fwdHeaders["accept-encoding"] = "identity";
    if (body.length > 0) fwdHeaders["content-length"] = String(body.length);

    const up = https.request(
      { hostname: UPSTREAM_HOST, port: UPSTREAM_PORT, path: reqPath, method: req.method, headers: fwdHeaders, timeout: 120000 },
      (upRes) => {
        const outHeaders = {};
        for (const [k, v] of Object.entries(upRes.headers)) {
          if (!HOP.has(k.toLowerCase()) && v !== undefined) outHeaders[k] = v;
        }
        outHeaders.connection = "close";
        res.writeHead(upRes.statusCode || 502, upRes.statusMessage, outHeaders);
        upRes.pipe(res);
      }
    );
    up.on("timeout", () => up.destroy(new Error("Upstream Gemini request timed out")));
    up.on("error", (err) => {
      if (!res.headersSent) {
        const payload = JSON.stringify({ error: { code: 502, message: "Gemini local relay error: " + err.message } });
        res.writeHead(502, { "content-type": "application/json", "content-length": Buffer.byteLength(payload), connection: "close" });
        res.end(payload);
      } else {
        res.destroy();
      }
    });
    if (body.length > 0) up.write(body);
    up.end();
  });
});

server.listen(0, "127.0.0.1", () => {
  const port = server.address().port;
  process.stdout.write(`RELAY_URL=http://127.0.0.1:${port}/v1beta\n`);
});

const ppIdx = process.argv.indexOf("--parent-pid");
const parentPid = ppIdx >= 0 ? Number(process.argv[ppIdx + 1]) : 0;
if (parentPid > 0) {
  setInterval(() => {
    try {
      process.kill(parentPid, 0);
    } catch {
      cleanupBaseUrl();
      server.close(() => process.exit(0));
      setTimeout(() => process.exit(0), 500).unref();
    }
  }, 1500).unref();
}

for (const sig of ["SIGTERM", "SIGINT"]) {
  process.on(sig, () => {
    server.close(() => process.exit(0));
    setTimeout(() => process.exit(0), 500).unref();
  });
}
