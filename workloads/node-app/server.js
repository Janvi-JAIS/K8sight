/**
 * K8sight Phase 2.6 — Node.js Validation Workload
 * 
 * Purpose:
 *   Independent, application-agnostic Node.js HTTP microservice designed to
 *   validate K8sight's generic Kubernetes workload discovery, telemetry ingestion,
 *   machine learning pattern detection, forward forecasting, and rightsizing logic.
 * 
 * Safety & Constraints:
 *   - Zero external npm dependencies (Node.js standard library only: http, url).
 *   - Binds to 0.0.0.0:3000.
 *   - /cpu-work duration is strictly validated and capped (maximum 5.0 seconds).
 *   - Clean signal handling for graceful shutdown under Kubernetes SIGTERM.
 */

const http = require('http');
const url = require('url');

const PORT = parseInt(process.env.PORT, 10) || 3000;
const HOST = process.env.HOST || '0.0.0.0';
const startTime = Date.now();

const server = http.createServer((req, res) => {
  const parsedUrl = url.parse(req.url, true);
  const pathname = parsedUrl.pathname;

  // Standard JSON response header
  res.setHeader('Content-Type', 'application/json');

  // 1. Root Identity Endpoint
  if (req.method === 'GET' && pathname === '/') {
    res.statusCode = 200;
    return res.end(JSON.stringify({
      app: 'node-app',
      purpose: 'k8sight-workload-validation',
      runtime: 'node.js',
      node_version: process.version,
      status: 'active',
      endpoints: {
        root: '/',
        health: '/health',
        cpu_work: '/cpu-work?duration=<seconds>'
      },
      timestamp: new Date().toISOString()
    }));
  }

  // 2. Health & Liveness/Readiness Probe Endpoint
  if (req.method === 'GET' && pathname === '/health') {
    const uptimeSeconds = Math.floor((Date.now() - startTime) / 1000);
    res.statusCode = 200;
    return res.end(JSON.stringify({
      status: 'ok',
      healthy: true,
      uptime_seconds: uptimeSeconds,
      timestamp: new Date().toISOString()
    }));
  }

  // 3. Controlled, Bounded CPU Work Endpoint
  if (req.method === 'GET' && pathname === '/cpu-work') {
    // Parse duration parameter (in seconds; e.g., duration=0.5 or duration=2)
    let requestedDurationSec = parseFloat(parsedUrl.query.duration);
    if (isNaN(requestedDurationSec) || requestedDurationSec <= 0) {
      requestedDurationSec = 1.0; // Default to 1.0 second
    }

    // Safety rule: strictly clamp duration between 50ms and 5000ms (5.0 seconds max)
    const targetMs = Math.min(Math.max(requestedDurationSec * 1000, 50), 5000);
    const startCompute = Date.now();
    const deadline = startCompute + targetMs;

    let iterations = 0;
    let x = 0.0001;

    // Synchronous CPU-bound mathematical loop (similar to hpa-example)
    while (Date.now() < deadline) {
      for (let i = 0; i < 1000; i++) {
        x += Math.sqrt(x);
      }
      iterations += 1000;
    }

    const elapsedMs = Date.now() - startCompute;

    res.statusCode = 200;
    return res.end(JSON.stringify({
      status: 'completed',
      workload_type: 'cpu_bound_synthetic',
      requested_duration_sec: requestedDurationSec,
      capped_target_ms: targetMs,
      actual_duration_ms: elapsedMs,
      iterations: iterations,
      result_checksum: Number(x.toFixed(4)),
      timestamp: new Date().toISOString()
    }));
  }

  // 4. Default 404 Route
  res.statusCode = 404;
  return res.end(JSON.stringify({
    error: 'not_found',
    message: `Path '${pathname}' not recognized on node-app validation server.`,
    available_endpoints: ['/', '/health', '/cpu-work?duration=<seconds>']
  }));
});

server.listen(PORT, HOST, () => {
  console.log(`[node-app] Validation server listening on http://${HOST}:${PORT}`);
  console.log(`[node-app] Runtime: Node.js ${process.version}, PID: ${process.pid}`);
});

// Graceful termination handling for Kubernetes SIGTERM
const shutdown = (signal) => {
  console.log(`[node-app] Received ${signal}, closing HTTP server gracefully...`);
  server.close(() => {
    console.log('[node-app] HTTP server closed cleanly. Exiting.');
    process.exit(0);
  });

  // Force exit after 5 seconds if active connections fail to close
  setTimeout(() => {
    console.error('[node-app] Shutdown timeout exceeded, forcing exit.');
    process.exit(1);
  }, 5000);
};

process.on('SIGTERM', () => shutdown('SIGTERM'));
process.on('SIGINT', () => shutdown('SIGINT'));

