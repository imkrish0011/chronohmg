import { spawn } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const LISTEN_HOST = process.env.HOST || "0.0.0.0";
const LISTEN_PORT = Number.parseInt(process.env.PORT || "3000", 10);
const DAEMON_HOST = "127.0.0.1";
const DB_DIR = path.join(os.tmpdir(), "chronohmg-dev");
const DB_PATH = process.env.CHRONOHMG_DB || path.join(DB_DIR, "brain.db");
const PYTHON_BIN = process.env.PYTHON || "python3";

function findFreePort(preferred) {
  return new Promise((resolve, reject) => {
    const tester = net.createServer();
    tester.once("error", () => {
      if (preferred !== 0) {
        findFreePort(0).then(resolve, reject);
        return;
      }
      reject(new Error("Could not allocate a free loopback port for chronohmgd"));
    });
    tester.listen(preferred, DAEMON_HOST, () => {
      const addr = tester.address();
      const port = typeof addr === "object" && addr ? addr.port : 0;
      tester.close((err) => (err ? reject(err) : resolve(port)));
    });
  });
}

function waitForDaemon(port, timeoutMs = 15000) {
  const start = Date.now();
  return new Promise((resolve, reject) => {
    const tick = () => {
      const req = http.get(
        {
          host: DAEMON_HOST,
          port,
          path: "/health",
          headers: { Host: `${DAEMON_HOST}:${port}` },
          timeout: 1000,
        },
        (res) => {
          res.resume();
          if (res.statusCode === 200) {
            resolve();
          } else if (Date.now() - start > timeoutMs) {
            reject(new Error(`chronohmgd health returned HTTP ${res.statusCode}`));
          } else {
            setTimeout(tick, 100);
          }
        },
      );
      req.on("error", () => {
        if (Date.now() - start > timeoutMs) {
          reject(new Error("Timed out waiting for chronohmgd /health"));
        } else {
          setTimeout(tick, 100);
        }
      });
      req.on("timeout", () => req.destroy());
    };
    tick();
  });
}

function isSameOriginHeader(origin, hostHeader) {
  if (!origin) return true;
  if (!hostHeader) return false;
  try {
    const u = new URL(origin);
    return u.host.toLowerCase() === hostHeader.trim().toLowerCase();
  } catch {
    return false;
  }
}

async function main() {
  fs.mkdirSync(DB_DIR, { recursive: true });
  const daemonPort = await findFreePort(
    Number.parseInt(process.env.CHRONOHMG_PORT || "7437", 10),
  );

  const srcDir = path.join(__dirname, "src");
  const pythonPath = process.env.PYTHONPATH
    ? `${srcDir}${path.delimiter}${process.env.PYTHONPATH}`
    : srcDir;

  const child = spawn(
    PYTHON_BIN,
    [
      "-m",
      "chronohmg.daemon.cli",
      "serve",
      "--host",
      DAEMON_HOST,
      "--port",
      String(daemonPort),
      "--db",
      DB_PATH,
    ],
    {
      cwd: __dirname,
      env: { ...process.env, PYTHONPATH: pythonPath },
      stdio: ["ignore", "pipe", "pipe"],
    },
  );

  let shuttingDown = false;
  const killChild = () => {
    if (!child.killed && child.exitCode === null) {
      try {
        child.kill("SIGTERM");
      } catch {
        // ignore
      }
    }
  };

  child.stdout.on("data", (chunk) => process.stdout.write(chunk));
  child.stderr.on("data", (chunk) => process.stderr.write(chunk));
  child.on("exit", (code, signal) => {
    if (!shuttingDown) {
      console.error(`chronohmgd exited unexpectedly (code=${code}, signal=${signal})`);
      process.exit(code ?? 1);
    }
  });
  process.on("exit", killChild);

  const shutdown = () => {
    if (shuttingDown) return;
    shuttingDown = true;
    killChild();
    setTimeout(() => {
      if (!child.killed && child.exitCode === null) {
        try {
          child.kill("SIGKILL");
        } catch {
          // ignore
        }
      }
      process.exit(0);
    }, 2000).unref();
  };

  process.on("SIGINT", shutdown);
  process.on("SIGTERM", shutdown);

  // Wait until chronohmgd /health is ready before opening port 3000 so readiness
  // probes never receive transient 503 responses.
  await waitForDaemon(daemonPort);

  const server = http.createServer((req, res) => {
    const method = (req.method || "GET").toUpperCase();
    const reqUrl = req.url || "/";
    const pathname = reqUrl.split("?", 1)[0];
    const isHead = method === "HEAD";

    if ((method === "GET" || isHead) && pathname === "/favicon.ico") {
      res.writeHead(204, { "Cache-Control": "public, max-age=3600" });
      res.end();
      return;
    }

    const isSafeReadPage =
      (method === "GET" || isHead) &&
      (pathname === "/" || pathname === "/ui" || pathname === "/health");

    if (!isSafeReadPage && !isSameOriginHeader(req.headers.origin, req.headers.host)) {
      res.writeHead(403, { "Content-Type": "application/json" });
      res.end(JSON.stringify({ error: "forbidden Origin header" }));
      return;
    }

    const targetPath = pathname === "/" ? `/ui${reqUrl.slice(1)}` : reqUrl;
    const headers = { ...req.headers };
    headers.host = `${DAEMON_HOST}:${daemonPort}`;
    if (headers.origin) {
      headers.origin = `http://${DAEMON_HOST}:${daemonPort}`;
    }
    if (isSafeReadPage) {
      delete headers["sec-fetch-site"];
    } else if (headers["sec-fetch-site"] === "cross-site") {
      headers["sec-fetch-site"] = "same-origin";
    }

    // Python BaseHTTPRequestHandler does not implement do_HEAD (returns 501), so
    // translate safe HEAD probes to upstream GET and suppress the response body.
    const upstreamMethod = isHead && isSafeReadPage ? "GET" : method;
    if (upstreamMethod === "GET") {
      delete headers["content-length"];
    }

    const proxyReq = http.request(
      {
        host: DAEMON_HOST,
        port: daemonPort,
        method: upstreamMethod,
        path: targetPath,
        headers,
      },
      (proxyRes) => {
        const outHeaders = { ...proxyRes.headers };
        if (isSafeReadPage && typeof outHeaders["content-security-policy"] === "string") {
          outHeaders["content-security-policy"] = outHeaders["content-security-policy"]
            .replace(/frame-ancestors\s+'none';?/i, "")
            .trim();
        }
        if (isSafeReadPage) {
          delete outHeaders["x-frame-options"];
        }
        res.writeHead(proxyRes.statusCode || 502, outHeaders);
        if (isHead) {
          proxyRes.resume();
          res.end();
        } else {
          proxyRes.pipe(res);
        }
      },
    );

    proxyReq.on("error", (err) => {
      if (!res.headersSent) {
        res.writeHead(502, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ error: "upstream daemon unavailable", detail: err.message }));
      } else {
        res.end();
      }
    });

    if (upstreamMethod === "GET" || isHead) {
      proxyReq.end();
    } else {
      req.pipe(proxyReq);
    }
  });

  const onListening = () => {
    console.log(
      `chronohmg dev server ready on http://${LISTEN_HOST}:${LISTEN_PORT} (daemon http://${DAEMON_HOST}:${daemonPort})`,
    );
  };

  server.on("error", (err) => {
    console.error(`Failed to bind port ${LISTEN_PORT}: ${err.message}`);
    shutdown();
  });

  server.listen(LISTEN_PORT, LISTEN_HOST, onListening);
}

main().catch((err) => {
  console.error(err instanceof Error ? err.message : String(err));
  process.exit(1);
});
