const API_PORT = "8765";
const LOOPBACK_HOSTS = new Set(["127.0.0.1", "localhost"]);

function getApiOrigin(): string {
  const hostname = window.location.hostname;
  if (!LOOPBACK_HOSTS.has(hostname)) {
    throw new Error("NEXUS solo permite vincular navegadores desde localhost o 127.0.0.1.");
  }
  return `${window.location.protocol}//${hostname}:${API_PORT}`;
}

export function apiUrl(path: string): string {
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  return `${getApiOrigin()}/api${normalizedPath}`;
}

let sessionBootstrap: Promise<void> | null = null;
let sessionReady = false;
let sessionVersion = 0;

/**
 * Vincula el navegador una sola vez por sesión del runtime.
 * Las llamadas simultáneas comparten la misma promesa de bootstrap.
 */
export async function establishBrowserSession(): Promise<void> {
  if (sessionReady) return;
  if (sessionBootstrap) return sessionBootstrap;

  const bootstrap = (async () => {
    const response = await window.fetch(apiUrl("/browser/session"), {
      method: "POST",
      credentials: "include",
      headers: { Accept: "application/json" },
    });

    const payload = await response.json().catch(() => null) as
      | { success?: boolean; message?: string }
      | null;

    if (!response.ok || payload?.success !== true) {
      throw new Error(payload?.message ?? `No se pudo vincular el navegador (HTTP ${response.status}).`);
    }

    sessionReady = true;
    sessionVersion += 1;
  })();

  sessionBootstrap = bootstrap;
  try {
    await bootstrap;
  } catch (error) {
    sessionReady = false;
    throw error;
  } finally {
    if (sessionBootstrap === bootstrap) {
      sessionBootstrap = null;
    }
  }
}

function normalizeApiRequest(input: RequestInfo | URL): RequestInfo | URL {
  if (typeof input === "string" || input instanceof URL) {
    const url = new URL(input.toString(), window.location.href);
    if (url.port === API_PORT && LOOPBACK_HOSTS.has(url.hostname) && LOOPBACK_HOSTS.has(window.location.hostname)) {
      url.hostname = window.location.hostname;
    }
    return url;
  }

  if (input instanceof Request) {
    const url = new URL(input.url);
    if (url.port === API_PORT && LOOPBACK_HOSTS.has(url.hostname) && LOOPBACK_HOSTS.has(window.location.hostname)) {
      url.hostname = window.location.hostname;
      return new Request(url.toString(), input);
    }
  }

  return input;
}

export async function apiFetch(input: RequestInfo | URL, init: RequestInit = {}): Promise<Response> {
  const request = normalizeApiRequest(input);

  // No enviar solicitudes de negocio sin haber vinculado primero el navegador.
  await establishBrowserSession();
  const requestSessionVersion = sessionVersion;

  // Una Request con body puede consumirse en el primer fetch; conservamos
  // una copia para el único reintento permitido después de un 401.
  const retryRequest = request instanceof Request ? request.clone() : request;
  const requestInit: RequestInit = { ...init, credentials: "include" };

  let response = await window.fetch(request, requestInit);

  if (response.status === 401) {
    // Si otra petición concurrente ya renovó la sesión, reutilizamos esa
    // renovación. De lo contrario invalidamos y compartimos un único bootstrap.
    if (sessionVersion === requestSessionVersion) {
      sessionReady = false;
      await establishBrowserSession();
    }

    response = await window.fetch(retryRequest, requestInit);
  }

  return response;
}
