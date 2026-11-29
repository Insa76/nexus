import test from "node:test";
import assert from "node:assert/strict";

let moduleSequence = 0;

async function loadClient(fetchImpl, hostname = "127.0.0.1") {
  globalThis.window = {
    location: {
      hostname,
      protocol: "http:",
      href: `http://${hostname}:5173/`,
    },
    fetch: fetchImpl,
  };
  moduleSequence += 1;
  return import(`../src/apiClient.ts?test=${moduleSequence}`);
}

function jsonResponse(payload, status = 200) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function urlOf(input) {
  return input instanceof Request ? input.url : input.toString();
}

test("establishes the browser session before the first API request", async () => {
  const calls = [];
  const client = await loadClient(async (input, init = {}) => {
    calls.push({ url: urlOf(input), credentials: init.credentials, method: init.method ?? "GET" });
    return urlOf(input).includes("/browser/session")
      ? jsonResponse({ success: true })
      : jsonResponse({ success: true, items: [] });
  });

  const response = await client.apiFetch("http://127.0.0.1:8765/api/processes");

  assert.equal(response.status, 200);
  assert.equal(calls.length, 2);
  assert.match(calls[0].url, /\/api\/browser\/session$/);
  assert.equal(calls[0].method, "POST");
  assert.match(calls[1].url, /\/api\/processes$/);
  assert.equal(calls[1].credentials, "include");
});

test("shares one browser-session bootstrap across concurrent initial requests", async () => {
  let releaseBootstrap;
  const bootstrapGate = new Promise((resolve) => { releaseBootstrap = resolve; });
  let bootstrapCalls = 0;
  let apiCalls = 0;
  const client = await loadClient(async (input) => {
    if (urlOf(input).includes("/browser/session")) {
      bootstrapCalls += 1;
      await bootstrapGate;
      return jsonResponse({ success: true });
    }
    apiCalls += 1;
    return jsonResponse({ success: true });
  });

  const first = client.apiFetch("http://127.0.0.1:8765/api/tasks");
  const second = client.apiFetch("http://127.0.0.1:8765/api/processes");
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(bootstrapCalls, 1);
  releaseBootstrap();
  const responses = await Promise.all([first, second]);

  assert.deepEqual(responses.map((response) => response.status), [200, 200]);
  assert.equal(bootstrapCalls, 1);
  assert.equal(apiCalls, 2);
});

test("renews an expired session once and retries the original request", async () => {
  let bootstrapCalls = 0;
  let apiCalls = 0;
  const client = await loadClient(async (input) => {
    if (urlOf(input).includes("/browser/session")) {
      bootstrapCalls += 1;
      return jsonResponse({ success: true });
    }
    apiCalls += 1;
    return apiCalls === 2
      ? jsonResponse({ success: false, message: "Autenticación requerida" }, 401)
      : jsonResponse({ success: true });
  });

  assert.equal((await client.apiFetch("http://127.0.0.1:8765/api/tasks")).status, 200);
  assert.equal((await client.apiFetch("http://127.0.0.1:8765/api/tasks")).status, 200);

  assert.equal(bootstrapCalls, 2);
  assert.equal(apiCalls, 3);
});

test("normalizes loopback host to the host used by the browser", async () => {
  const calls = [];
  const client = await loadClient(async (input) => {
    calls.push(urlOf(input));
    return calls.at(-1).includes("/browser/session")
      ? jsonResponse({ success: true })
      : jsonResponse({ success: true });
  }, "localhost");

  await client.apiFetch("http://127.0.0.1:8765/api/tasks");

  assert.match(calls[0], /^http:\/\/localhost:8765\/api\/browser\/session$/);
  assert.match(calls[1], /^http:\/\/localhost:8765\/api\/tasks$/);
});

test("allows a later attempt after browser-session bootstrap fails", async () => {
  let bootstrapCalls = 0;
  let apiCalls = 0;
  const client = await loadClient(async (input) => {
    if (urlOf(input).includes("/browser/session")) {
      bootstrapCalls += 1;
      return bootstrapCalls === 1
        ? jsonResponse({ success: false, message: "Origen web no permitido." }, 403)
        : jsonResponse({ success: true });
    }
    apiCalls += 1;
    return jsonResponse({ success: true });
  });

  await assert.rejects(
    client.apiFetch("http://127.0.0.1:8765/api/tasks"),
    /Origen web no permitido/,
  );
  assert.equal((await client.apiFetch("http://127.0.0.1:8765/api/tasks")).status, 200);
  assert.equal(bootstrapCalls, 2);
  assert.equal(apiCalls, 1);
});

test("shares one session renewal across concurrent 401 responses", async () => {
  let bootstrapCalls = 0;
  let apiCalls = 0;
  let releaseUnauthorizedResponses;
  const unauthorizedGate = new Promise((resolve) => { releaseUnauthorizedResponses = resolve; });
  let unauthorizedRequestsReady;
  const readyGate = new Promise((resolve) => { unauthorizedRequestsReady = resolve; });

  const client = await loadClient(async (input) => {
    if (urlOf(input).includes("/browser/session")) {
      bootstrapCalls += 1;
      return jsonResponse({ success: true });
    }

    apiCalls += 1;
    if (apiCalls <= 2) {
      if (apiCalls === 2) unauthorizedRequestsReady();
      await unauthorizedGate;
      return jsonResponse({ success: false }, 401);
    }
    return jsonResponse({ success: true });
  });

  // Establece la sesión inicial antes de probar dos solicitudes expiradas.
  await client.establishBrowserSession();
  const first = client.apiFetch("http://127.0.0.1:8765/api/tasks");
  const second = client.apiFetch("http://127.0.0.1:8765/api/processes");
  await readyGate;
  releaseUnauthorizedResponses();
  const responses = await Promise.all([first, second]);

  assert.deepEqual(responses.map((response) => response.status), [200, 200]);
  assert.equal(bootstrapCalls, 2);
  assert.equal(apiCalls, 4);
});
