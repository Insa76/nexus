const {
  app,
  BrowserWindow,
  ipcMain,
  screen,
  Tray,
  Menu,
  nativeImage,
  globalShortcut,
  shell,
  session,
} = require("electron");

const path = require("path");
const fs = require("fs");
const { spawn, spawnSync } = require("child_process");
const crypto = require("crypto");

const DEVELOPMENT_ROOT = path.resolve(__dirname, "..");
const IS_PORTABLE = app.isPackaged || fs.existsSync(path.join(process.resourcesPath, "nexus-runtime"));
const ROOT_DIR = IS_PORTABLE
  ? path.join(process.resourcesPath, "nexus-runtime")
  : DEVELOPMENT_ROOT;
const CONSOLE_DIR = IS_PORTABLE
  ? path.join(process.resourcesPath, "console")
  : path.join(ROOT_DIR, "apps", "console");
const UV_EXECUTABLE = IS_PORTABLE
  ? path.join(process.resourcesPath, "uv", "uv.exe")
  : "uv";
const SMOKE_TEST_MODE = process.argv.includes("--smoke-test");

// El smoke test del actualizador nunca debe tocar el perfil real de Electron.
const isolatedUserData = process.env.NEXUS_USER_DATA_DIR;
if (SMOKE_TEST_MODE) {
  if (!isolatedUserData || !isolatedUserData.trim()) {
    throw new Error("El smoke test requiere NEXUS_USER_DATA_DIR para aislar la persistencia.");
  }
  const isolatedPath = path.resolve(isolatedUserData);
  fs.mkdirSync(isolatedPath, { recursive: true });
  app.setPath("userData", isolatedPath);
  app.setPath("sessionData", path.join(isolatedPath, "session-data"));
  app.setPath("crashDumps", path.join(isolatedPath, "crash-dumps"));
  if (path.resolve(app.getPath("userData")).toLowerCase() !== isolatedPath.toLowerCase()) {
    throw new Error("No se pudo aislar el directorio userData de Electron.");
  }
}

const API_URL = "http://127.0.0.1:8765/api/status";
const RUNTIME_BUILD_ID = "nexus6-v1-20261201-updater-isolation-r1";
function loadOrCreateApiToken() {
  const tokenPath = path.join(app.getPath("userData"), "api-token");
  fs.mkdirSync(path.dirname(tokenPath), { recursive: true });
  try {
    const existing = fs.readFileSync(tokenPath, "utf8").trim();
    if (/^[a-f0-9]{64}$/.test(existing)) return existing;
  } catch {
    // El token se crea de forma atómica debajo.
  }
  const token = crypto.randomBytes(32).toString("hex");
  try {
    fs.writeFileSync(tokenPath, token, { encoding: "utf8", flag: "wx", mode: 0o600 });
    return token;
  } catch (error) {
    if (error.code === "EEXIST") {
      const raced = fs.readFileSync(tokenPath, "utf8").trim();
      if (/^[a-f0-9]{64}$/.test(raced)) return raced;
    }
    throw error;
  }
}
let API_TOKEN = null;
const CONSOLE_URL = "http://127.0.0.1:5173/assistant";
const CONSOLE_BROWSER_URL = IS_PORTABLE
  ? "http://127.0.0.1:8765/"
  : "http://127.0.0.1:5173/";

const ORB_SIZE = 88;
const PANEL_WIDTH = 420;
const PANEL_HEIGHT = 320;
const EDGE_MARGIN = 24;

const STARTUP_TIMEOUT_MS = IS_PORTABLE ? 600000 : 180000;

let win = null;
let tray = null;
let quitting = false;
let startupPromise = null;

let runtimeProcess = null;
let runtimeStartedByThisInstance = false;
let consoleProcess = null;
let voiceProcess = null;
let voiceStdoutBuffer = "";
let voiceErrorEmitted = false;
let voiceStoppedEmitted = false;

const ownedProcesses = new Set();
const hasSingleInstanceLock = app.requestSingleInstanceLock();

if (!hasSingleInstanceLock) {
  app.quit();
} else {
  app.on("second-instance", () => {
    // Una segunda apertura debe reutilizar la instancia activa y no
    // crear otro servidor, otra bandeja ni otra ventana de presencia.
    if (win && !win.isDestroyed()) {
      showWindow();
    }
  });
}

function getLogFilePath() {
  try {
    const logDir = path.join(app.getPath("userData"), "logs");
    fs.mkdirSync(logDir, { recursive: true });
    return path.join(logDir, "nexus-desktop.log");
  } catch {
    return null;
  }
}

function log(message) {
  const line = `[${new Date().toISOString()}] [NEXUS DESKTOP] ${String(message)}`;
  console.log(line);

  try {
    const logFile = getLogFilePath();
    if (logFile) {
      fs.appendFileSync(logFile, `${line}\n`, "utf8");
    }
  } catch (error) {
    console.error(`[NEXUS DESKTOP] No se pudo escribir el log: ${error.message}`);
  }
}

function logRuntimeOutput(label, chunk) {
  const output = chunk.toString("utf8").replace(/\r/g, "").trim();
  if (!output) return;

  for (const line of output.split("\n")) {
    if (line.trim()) {
      log(`[${label}] ${line}`);
    }
  }
}

function runtimeEnvironment() {
  const env = { ...process.env };

  // El runtime debe usar UTF-8 aunque Electron se abra desde el Explorador
  // de Windows y no herede variables configuradas en PowerShell.
  env.PYTHONIOENCODING = "utf-8";
  env.PYTHONUTF8 = "1";
  env.PYTHONUNBUFFERED = "1";
  env.NEXUS_API_TOKEN = API_TOKEN;

  if (IS_PORTABLE) {
    const dataDir = path.join(app.getPath("userData"), "runtime");
    env.NEXUS_CONSOLE_DIST = CONSOLE_DIR;
    env.UV_PROJECT_ENVIRONMENT = path.join(dataDir, "python-env");
    env.UV_CACHE_DIR = path.join(dataDir, "uv-cache");

    // El servidor Python inicia el reconocedor local mediante shutil.which("uv").
    // En portable, uv no está instalado globalmente: agregamos el directorio
    // que contiene el ejecutable incluido en resources para que la API web
    // pueda localizarlo sin depender del PATH del usuario.
    const currentPath = env.PATH || env.Path || "";
    const bundledUvDirectory = path.dirname(UV_EXECUTABLE);
    env.PATH = currentPath
      .split(path.delimiter)
      .some((entry) => entry.toLowerCase() === bundledUvDirectory.toLowerCase())
      ? currentPath
      : `${bundledUvDirectory}${path.delimiter}${currentPath}`;
  }
  return env;
}


function isProcessAlive(child) {
  return Boolean(
    child &&
    child.pid &&
    child.exitCode === null &&
    child.signalCode === null
  );
}

function trackProcess(child) {
  if (!child || !child.pid) return;

  ownedProcesses.add(child);

  child.once("close", () => {
    ownedProcesses.delete(child);
  });
}

async function isEndpointReady(url) {
  let timeout = null;
  try {
    const controller = new AbortController();
    timeout = setTimeout(() => controller.abort(), 2500);
    const response = await fetch(url, {
      method: "GET",
      headers: { Authorization: `Bearer ${API_TOKEN}` },
      signal: controller.signal,
    });
    return response.ok;
  } catch {
    return false;
  } finally {
    if (timeout) clearTimeout(timeout);
  }
}

async function getRuntimeStatus() {
  let timeout = null;
  try {
    const controller = new AbortController();
    timeout = setTimeout(() => controller.abort(), 2500);
    const response = await fetch(API_URL, {
      method: "GET",
      headers: { Authorization: `Bearer ${API_TOKEN}` },
      signal: controller.signal,
    });
    const payload = await response.json().catch(() => null);
    return {
      httpOk: response.ok,
      statusCode: response.status,
      payload: payload && typeof payload === "object" ? payload : null,
    };
  } catch {
    return null;
  } finally {
    if (timeout) clearTimeout(timeout);
  }
}

function validateRuntimeIdentity(payload) {
  const expectedRoot = path.resolve(ROOT_DIR).toLowerCase();
  const actualRoot = typeof payload?.runtime_root === "string"
    ? path.resolve(payload.runtime_root).toLowerCase()
    : "";

  if (payload?.runtime_build !== RUNTIME_BUILD_ID || actualRoot !== expectedRoot) {
    throw new Error(
      "El puerto 8765 está siendo utilizado por otra instancia o versión de NEXUS. " +
      "Cerrá las instancias anteriores antes de iniciar esta distribución."
    );
  }
}

async function waitForEndpoint(
  url,
  name,
  child,
  timeoutMs = STARTUP_TIMEOUT_MS
) {
  const deadline = Date.now() + timeoutMs;

  while (Date.now() < deadline) {
    if (quitting) {
      throw new Error(
        "El inicio de NEXUS fue cancelado."
      );
    }

    if (child && !isProcessAlive(child)) {
      throw new Error(
        `${name} terminó antes de estar disponible.`
      );
    }

    if (url === API_URL) {
      const runtime = await getRuntimeStatus();
      if (runtime) {
        if (!runtime.httpOk || !runtime.payload) {
          throw new Error("El puerto 8765 está ocupado por un servicio que no es NEXUS.");
        }
        validateRuntimeIdentity(runtime.payload);
        log(`${name} disponible y verificado.`);
        return;
      }
    } else if (await isEndpointReady(url)) {
      log(`${name} disponible.`);
      return;
    }

    await new Promise((resolve) =>
      setTimeout(resolve, 750)
    );
  }

  throw new Error(
    `Tiempo agotado esperando ${name}: ${url}`
  );
}

function spawnRuntime() {
  log("Iniciando runtime Python...");

  const child = spawn(
    UV_EXECUTABLE,
    [
      "run",
      "--locked",
      "--all-packages",
      "--no-dev",
      "--project",
      ROOT_DIR,
      "python",
      "-u",
      "server.py",
    ],
    {
      cwd: ROOT_DIR,
      windowsHide: true,
      // Capturamos stdout/stderr para diagnosticar fallos del runtime portable.
      stdio: ["ignore", "pipe", "pipe"],
      env: runtimeEnvironment(),
    }
  );

  runtimeProcess = child;
  runtimeStartedByThisInstance = true;
  trackProcess(child);

  if (child.stdout) {
    child.stdout.on("data", (chunk) => {
      logRuntimeOutput("RUNTIME", chunk);
    });
  }

  if (child.stderr) {
    child.stderr.on("data", (chunk) => {
      logRuntimeOutput("RUNTIME ERROR", chunk);
    });
  }

  child.on("error", (error) => {
    log(`Error iniciando runtime: ${error.stack || error.message}`);
  });

  child.on("close", (code, signal) => {
    if (runtimeProcess === child) {
      runtimeProcess = null;
      runtimeStartedByThisInstance = false;
    }

    if (!quitting) {
      log(`Runtime finalizó. Código: ${code}; señal: ${signal || "ninguna"}.`);
    }
  });

  return child;
}

function spawnConsole() {
  log("Iniciando consola React...");

  const child = spawn(
    "npm.cmd",
    [
      "run",
      "dev",
      "--",
      "--host",
      "127.0.0.1",
      "--port",
      "5173",
      "--strictPort",
    ],
    {
      cwd: CONSOLE_DIR,
      windowsHide: true,
      shell: true,
      stdio: "ignore",
    }
  );

  consoleProcess = child;
  trackProcess(child);

  child.on("error", (error) => {
    log(`Error iniciando consola: ${error.message}`);
  });

  child.on("close", (code) => {
    if (consoleProcess === child) {
      consoleProcess = null;
    }

    if (!quitting) {
      log(`Consola finalizó con código ${code}.`);
    }
  });

  return child;
}

async function ensureServices() {
  log(`Modo: ${IS_PORTABLE ? "portable" : "desarrollo"}`);
  log(`Directorio runtime: ${ROOT_DIR}`);
  log(`Ejecutable uv: ${UV_EXECUTABLE}`);

  if (IS_PORTABLE) {
    for (const requiredPath of [
      ROOT_DIR,
      path.join(ROOT_DIR, "server.py"),
      path.join(ROOT_DIR, "pyproject.toml"),
      path.join(ROOT_DIR, "uv.lock"),
      path.join(ROOT_DIR, "packages"),
      path.join(ROOT_DIR, "electron", "voice_listener.py"),
      CONSOLE_DIR,
      path.join(CONSOLE_DIR, "index.html"),
      UV_EXECUTABLE,
    ]) {
      if (!fs.existsSync(requiredPath)) {
        throw new Error(`Falta un componente de la distribución portable: ${requiredPath}`);
      }
    }
  }

  const existingRuntime = await getRuntimeStatus();

  if (existingRuntime) {
    if (!existingRuntime.httpOk || !existingRuntime.payload) {
      throw new Error("El puerto 8765 está ocupado por un servicio que no es NEXUS.");
    }
    validateRuntimeIdentity(existingRuntime.payload);
    log("Runtime de esta distribución detectado y validado.");
  } else {
    const child = spawnRuntime();
    await waitForEndpoint(API_URL, "Runtime NEXUS", child);
  }

  if (IS_PORTABLE) {
    return;
  }

  let consoleReady = await isEndpointReady(
    "http://127.0.0.1:5173/"
  );

  if (!consoleReady) {
    const child = spawnConsole();

    await waitForEndpoint(
      "http://127.0.0.1:5173/",
      "Consola React",
      child
    );
  } else {
    log("Consola existente detectada. No se inicia otra.");
  }
}

function getTrayImage() {
  const svg = `
    <svg xmlns="http://www.w3.org/2000/svg"
         width="32" height="32" viewBox="0 0 32 32">
      <circle cx="16" cy="16" r="13"
              fill="#071725"
              stroke="#7ad8ff"
              stroke-width="1.5"/>
      <circle cx="16" cy="16" r="7"
              fill="#247eb1"
              stroke="#b4eaff"
              stroke-width="1"/>
      <circle cx="13" cy="12" r="2"
              fill="#ffffff"/>
    </svg>
  `;

  return nativeImage.createFromDataURL(
    `data:image/svg+xml;base64,${Buffer.from(svg).toString("base64")}`
  );
}

function positionWindow(expanded) {
  if (!win || win.isDestroyed()) return;

  const area = screen
    .getDisplayMatching(win.getBounds())
    .workArea;

  if (expanded) {
    win.setBounds({
      x: Math.max(
        area.x + EDGE_MARGIN,
        area.x + area.width - PANEL_WIDTH - EDGE_MARGIN
      ),
      y: Math.max(
        area.y + EDGE_MARGIN,
        area.y + area.height - PANEL_HEIGHT - EDGE_MARGIN
      ),
      width: PANEL_WIDTH,
      height: PANEL_HEIGHT,
    });
  } else {
    win.setBounds({
      x: area.x + area.width - ORB_SIZE - EDGE_MARGIN,
      y: area.y + area.height - ORB_SIZE - EDGE_MARGIN,
      width: ORB_SIZE,
      height: ORB_SIZE,
    });
  }
}

function showWindow() {
  if (!win || win.isDestroyed()) return;

  win.show();
  win.focus();
}

async function openConsole() {
  if (!(await isEndpointReady(API_URL))) {
    log("No se puede abrir la consola: el runtime todavia no esta disponible.");
    return;
  }

  await shell.openExternal(CONSOLE_BROWSER_URL);
  log("Consola completa solicitada en el navegador predeterminado.");
}
function toggleWindow() {
  if (!win || win.isDestroyed()) return;

  if (win.isVisible()) {
    win.hide();
  } else {
    showWindow();
  }
}

function createWindow() {
  const area = screen.getPrimaryDisplay().workArea;

  win = new BrowserWindow({
    x: area.x + area.width - ORB_SIZE - EDGE_MARGIN,
    y: area.y + area.height - ORB_SIZE - EDGE_MARGIN,
    width: ORB_SIZE,
    height: ORB_SIZE,

    frame: false,
    transparent: true,
    backgroundColor: "#00000000",

    alwaysOnTop: true,
    resizable: false,
    movable: false,
    skipTaskbar: true,
    hasShadow: false,
    show: false,

    webPreferences: {
      nodeIntegration: false,
      contextIsolation: true,
      preload: path.join(__dirname, "preload.js"),
    },
  });

  win.setAlwaysOnTop(true);
  win.webContents.setWindowOpenHandler(({ url }) => {
    // No permitir ventanas secundarias ni navegación a sitios externos.
    log(`Ventana emergente bloqueada: ${url}`);
    return { action: "deny" };
  });
  win.webContents.on("will-navigate", (event, url) => {
    const allowed = url.startsWith("http://127.0.0.1:8765/")
      || url.startsWith("http://127.0.0.1:5173/");
    if (!allowed) {
      event.preventDefault();
      log(`Navegación bloqueada: ${url}`);
    }
  });

  if (IS_PORTABLE) {
    win.loadURL("http://127.0.0.1:8765/assistant");
  } else {
    win.loadURL(CONSOLE_URL);
  }

  win.once("ready-to-show", () => {
    if (!quitting) {
      win.show();
    }
  });

  win.on("close", (event) => {
    if (!quitting) {
      event.preventDefault();
      win.hide();
    }
  });

  win.on("closed", () => {
    win = null;
  });

  return win;
}

function createTray() {
  tray = new Tray(getTrayImage());

  tray.setToolTip("NEXUS - Asistente local");

  const menu = Menu.buildFromTemplate([
    {
      label: "Abrir NEXUS Presencia",
      click: showWindow,
    },
    {
      label: "Abrir consola completa en el navegador",
      click: () => {
        void openConsole();
      },
    },
    {
      label: "Ocultar NEXUS Presencia",
      click: () => win?.hide(),
    },
    {
      type: "separator",
    },
    {
      label: "Salir de NEXUS",
      click: () => app.quit(),
    },
  ]);

  tray.setContextMenu(menu);

  tray.on("double-click", showWindow);
}

function sendVoiceEvent(payload) {
  if (!win || win.isDestroyed() || !win.webContents || win.webContents.isDestroyed()) {
    return;
  }
  win.webContents.send("nexus-assistant:voice-event", payload);
}

function handleVoiceOutput(chunk) {
  voiceStdoutBuffer += chunk.toString("utf8").replace(/\r/g, "");
  const lines = voiceStdoutBuffer.split("\n");
  voiceStdoutBuffer = lines.pop() ?? "";

  for (const line of lines) {
    const normalized = line.trim();
    if (!normalized) continue;
    try {
      const payload = JSON.parse(normalized);
      if (!payload || typeof payload !== "object" || typeof payload.type !== "string") {
        throw new Error("evento de voz sin tipo");
      }
      if (!["status", "partial", "final", "error", "stopped"].includes(payload.type)) {
        throw new Error(`tipo de evento de voz desconocido: ${payload.type}`);
      }
      if (payload.type === "error") voiceErrorEmitted = true;
      if (payload.type === "stopped") voiceStoppedEmitted = true;
      sendVoiceEvent(payload);
    } catch (error) {
      log(`[VOICE OUTPUT] ${normalized} (${error.message})`);
    }
  }
}

async function startVoiceProcess() {
  if (voiceProcess && isProcessAlive(voiceProcess)) {
    return { success: true, message: "El reconocimiento de voz ya está iniciado." };
  }

  const voiceListenerPath = path.join(ROOT_DIR, "electron", "voice_listener.py");
  if (!fs.existsSync(voiceListenerPath)) {
    throw new Error(`No se encontró el reconocedor de voz: ${voiceListenerPath}`);
  }

  voiceStdoutBuffer = "";
  voiceErrorEmitted = false;
  voiceStoppedEmitted = false;
  log("Iniciando reconocimiento de voz local (Vosk)...");

  const child = spawn(
    UV_EXECUTABLE,
    [
      "run",
      "--locked",
      "--all-packages",
      "--no-dev",
      "--with",
      "vosk==0.3.45",
      "--with",
      "sounddevice==0.5.6",
      "--project",
      ROOT_DIR,
      "python",
      "-u",
      voiceListenerPath,
    ],
    {
      cwd: ROOT_DIR,
      windowsHide: true,
      stdio: ["pipe", "pipe", "pipe"],
      env: runtimeEnvironment(),
    }
  );

  voiceProcess = child;
  trackProcess(child);

  if (child.stdout) {
    child.stdout.on("data", handleVoiceOutput);
  }
  if (child.stderr) {
    child.stderr.on("data", (chunk) => logRuntimeOutput("VOICE", chunk));
  }
  child.on("error", (error) => {
    log(`Error iniciando reconocimiento de voz: ${error.message}`);
    voiceErrorEmitted = true;
    sendVoiceEvent({ type: "error", message: `No se pudo iniciar el reconocimiento de voz: ${error.message}` });
    if (voiceProcess === child) voiceProcess = null;
  });
  child.on("close", (code, signal) => {
    const trailing = voiceStdoutBuffer.trim();
    voiceStdoutBuffer = "";
    if (trailing) handleVoiceOutput(Buffer.from(`${trailing}\n`, "utf8"));
    if (voiceProcess === child) voiceProcess = null;
    if (code !== 0 && !voiceErrorEmitted) {
      sendVoiceEvent({
        type: "error",
        message: `El reconocedor de voz finalizó inesperadamente (código ${code ?? "—"}, señal ${signal ?? "—"}).`,
      });
    }
    if (!voiceStoppedEmitted) {
      voiceStoppedEmitted = true;
      sendVoiceEvent({ type: "stopped", message: "Reconocimiento de voz detenido." });
    }
    log(`Reconocimiento de voz finalizado (código ${code ?? "—"}, señal ${signal ?? "—"}).`);
  });

  try {
    await new Promise((resolve, reject) => {
      child.once("spawn", resolve);
      child.once("error", reject);
    });
  } catch (error) {
    if (voiceProcess === child) voiceProcess = null;
    throw new Error(`No se pudo iniciar el proceso de voz: ${error.message}`);
  }

  return { success: true, message: "Reconocimiento de voz local iniciado." };
}

async function stopVoiceProcess() {
  const child = voiceProcess;
  if (!child || !isProcessAlive(child)) {
    voiceProcess = null;
    return { success: true, message: "El reconocimiento de voz ya estaba detenido." };
  }

  try {
    if (child.stdin && child.stdin.writable) {
      child.stdin.write("STOP\n");
    }
  } catch (error) {
    log(`No se pudo enviar STOP al reconocedor de voz: ${error.message}`);
  }

  let stopped = await waitForChildClose(child, 15000);
  if (!stopped && isProcessAlive(child)) {
    log("El reconocedor de voz no respondió a STOP; se solicita cierre gradual del proceso.");
    stopped = await terminateChildGracefully(child, 5000);
  }

  if (voiceProcess === child) voiceProcess = null;
  if (!stopped && isProcessAlive(child)) {
    return { success: false, message: "El proceso de reconocimiento de voz no pudo detenerse." };
  }
  return { success: true, message: "Reconocimiento de voz detenido." };
}

function registerIpc() {
  ipcMain.on(
    "nexus-assistant:set-expanded",
    (event, expanded) => {
      if (
        !win ||
        event.sender !== win.webContents
      ) {
        return;
      }

      positionWindow(Boolean(expanded));
    }
  );

  ipcMain.handle("nexus-assistant:voice-start", async (event) => {
    if (!win || event.sender !== win.webContents) {
      return { success: false, message: "Solicitud de voz no autorizada." };
    }
    try {
      return await startVoiceProcess();
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      if (!voiceErrorEmitted) {
        voiceErrorEmitted = true;
        sendVoiceEvent({ type: "error", message });
      }
      return { success: false, message };
    }
  });

  ipcMain.handle("nexus-assistant:voice-stop", async (event) => {
    if (!win || event.sender !== win.webContents) {
      return { success: false, message: "Solicitud de voz no autorizada." };
    }
    return await stopVoiceProcess();
  });
}

function waitForChildClose(child, timeoutMs = 12000) {
  if (!child || child.exitCode !== null) return Promise.resolve(true);
  return new Promise((resolve) => {
    let settled = false;
    const finish = (value) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      child.removeListener("close", onClose);
      resolve(value);
    };
    const onClose = () => finish(true);
    const timer = setTimeout(() => finish(false), timeoutMs);
    child.once("close", onClose);
  });
}

function waitForWindowLoad(window, timeoutMs = 30000) {
  return new Promise((resolve, reject) => {
    let settled = false;
    const finish = (error = null) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      window.webContents.removeListener("did-finish-load", onFinish);
      window.webContents.removeListener("did-fail-load", onFail);
      if (error) reject(error);
      else resolve(true);
    };
    const onFinish = () => finish();
    const onFail = (_event, code, description, _url, isMainFrame) => {
      if (!isMainFrame) return;
      finish(new Error(`La ventana de NEXUS no pudo cargar la interfaz (${code}): ${description}`));
    };
    const timer = setTimeout(
      () => finish(new Error(`Tiempo agotado esperando la interfaz de NEXUS (${timeoutMs} ms).`)),
      timeoutMs
    );
    window.webContents.once("did-finish-load", onFinish);
    window.webContents.on("did-fail-load", onFail);
  });
}

async function gracefulQuit() {
  await stopVoiceProcess();

  // Detener primero Vite; el runtime recibe una solicitud autenticada para
  // recorrer su finally, apagar servicios y cerrar SQLite ordenadamente.
  if (consoleProcess && isProcessAlive(consoleProcess)) {
    await terminateChildGracefully(consoleProcess, 5000);
  }

  if (runtimeProcess && isProcessAlive(runtimeProcess)) {
    try {
      await fetch("http://127.0.0.1:8765/api/shutdown", {
        method: "POST",
        headers: { Authorization: `Bearer ${API_TOKEN}` },
        signal: AbortSignal.timeout(4000),
      });
    } catch (error) {
      log(`No se pudo solicitar apagado ordenado del runtime: ${error.message}`);
    }
    const stopped = await waitForChildClose(runtimeProcess, 12000);
    if (!stopped && isProcessAlive(runtimeProcess)) {
      log("El runtime no respondió al apagado ordenado; se aplica cierre gradual del proceso y luego fallback forzado.");
      await terminateChildGracefully(runtimeProcess, 5000);
    }
  }

  await stopOwnedProcesses();
  app.quit();
}

async function terminateChildGracefully(child, timeoutMs = 5000) {
  if (!child || !isProcessAlive(child)) return true;

  if (process.platform === "win32") {
    // Sin /F, taskkill intenta cerrar el proceso y su árbol de forma no forzada.
    spawnSync(
      "taskkill",
      ["/PID", String(child.pid), "/T"],
      { windowsHide: true, stdio: "ignore" }
    );
  } else {
    try {
      child.kill("SIGTERM");
    } catch {
      // El proceso puede haber finalizado.
    }
  }

  if (await waitForChildClose(child, timeoutMs)) return true;
  if (!isProcessAlive(child)) return true;

  log(`El proceso ${child.pid} no cerró gradualmente; aplicando terminación forzada.`);
  if (process.platform === "win32") {
    terminateChild(child);
  } else {
    try {
      child.kill("SIGKILL");
    } catch {
      // El proceso puede haber finalizado entre la comprobación y la señal.
    }
  }
  return waitForChildClose(child, 5000);
}

function terminateChild(child) {
  if (!child || !child.pid) return;

  if (process.platform === "win32") {
    spawnSync(
      "taskkill",
      ["/PID", String(child.pid), "/T", "/F"],
      { windowsHide: true, stdio: "ignore" }
    );
  } else {
    try {
      child.kill("SIGTERM");
    } catch {
      // El proceso puede haber finalizado.
    }
  }
}

async function stopOwnedProcesses() {
  for (const child of [...ownedProcesses]) {
    await terminateChildGracefully(child, 5000);
  }

  ownedProcesses.clear();
  runtimeProcess = null;
  runtimeStartedByThisInstance = false;
  consoleProcess = null;
  voiceProcess = null;
}

async function initialize() {
  if (startupPromise) {
    return startupPromise;
  }

  startupPromise = (async () => {
    try {
      log("Comprobando servicios...");

      await ensureServices();

      if (quitting) return;

      if (SMOKE_TEST_MODE) {
        quitting = true;
        const smokeWindow = createWindow();
        await waitForWindowLoad(smokeWindow, 30000);
        const uiState = await smokeWindow.webContents.executeJavaScript(`(() => ({
          assistantMounted: Boolean(document.querySelector(".presence")),
          voiceBridge: Boolean(window.nexusDesktop
            && typeof window.nexusDesktop.startVoice === "function"
            && typeof window.nexusDesktop.stopVoice === "function"
            && typeof window.nexusDesktop.onVoiceEvent === "function")
        }))()`);
        if (!uiState?.assistantMounted || !uiState?.voiceBridge) {
          throw new Error("La interfaz React o el puente seguro de voz no quedó disponible en Electron.");
        }
        log("Smoke test: Electron, runtime, React y preload/voice bridge respondieron correctamente.");
        if (smokeWindow && !smokeWindow.isDestroyed()) smokeWindow.destroy();
        win = null;

        if (runtimeStartedByThisInstance && runtimeProcess && isProcessAlive(runtimeProcess)) {
          try {
            await fetch("http://127.0.0.1:8765/api/shutdown", {
              method: "POST",
              headers: { Authorization: `Bearer ${API_TOKEN}` },
              signal: AbortSignal.timeout(4000),
            });
          } catch (error) {
            log(`Smoke test: no se pudo solicitar el apagado ordenado: ${error.message}`);
          }
          const stopped = await waitForChildClose(runtimeProcess, 15000);
          if (!stopped && isProcessAlive(runtimeProcess)) {
            await terminateChildGracefully(runtimeProcess, 5000);
          }
        }
        await stopOwnedProcesses();
        app.exit(0);
        return;
      }

      createWindow();
      createTray();

      globalShortcut.register(
        "Control+Space",
        toggleWindow
      );

      globalShortcut.register(
        "Control+Shift+N",
        () => {
          void openConsole();
        }
      );

      // La distribución portable mantiene las dos experiencias:
      // Presencia en Electron y consola completa en el navegador.
// El inicio automático queda desactivado
      // hasta que exista un instalador de producción.
      app.setLoginItemSettings({
        openAtLogin: false,
      });

      log("NEXUS Desktop está disponible.");
    } catch (error) {
      log(error.stack || error.message);

      if (SMOKE_TEST_MODE) {
        if (runtimeStartedByThisInstance && runtimeProcess && isProcessAlive(runtimeProcess)) {
          try {
            await fetch("http://127.0.0.1:8765/api/shutdown", {
              method: "POST",
              headers: { Authorization: `Bearer ${API_TOKEN}` },
              signal: AbortSignal.timeout(4000),
            });
            await waitForChildClose(runtimeProcess, 12000);
          } catch (shutdownError) {
            log(`Smoke test: fallo al limpiar runtime tras error: ${shutdownError.message}`);
          }
        }
        await stopOwnedProcesses();
        app.exit(1);
        return;
      }

      const { dialog } = require("electron");

      dialog.showErrorBox(
        "No se pudo iniciar NEXUS",
        `${error.message}\n\n${IS_PORTABLE
          ? "Revisá la conexión a Internet si es el primer inicio y que la carpeta resources esté completa."
          : "Revisá que uv y las dependencias del proyecto estén instalados."}`
      );

      app.quit();
    }
  })();

  return startupPromise;
}

app.whenReady().then(() => {
  if (!hasSingleInstanceLock) return;
  API_TOKEN = loadOrCreateApiToken();
  // Electron agrega el token sólo a solicitudes dirigidas al runtime local.
  // Esto cubre fetch y EventSource sin exponer el secreto al JavaScript web.
  session.defaultSession.webRequest.onBeforeSendHeaders(
    { urls: ["http://127.0.0.1:8765/*", "http://localhost:8765/*"] },
    (details, callback) => {
      const headers = { ...details.requestHeaders };
      headers.Authorization = `Bearer ${API_TOKEN}`;
      callback({ requestHeaders: headers });
    },
  );
  registerIpc();
  return initialize();
});

app.on("activate", () => {
  if (win && !win.isDestroyed()) {
    showWindow();
  }
});

let gracefulQuitStarted = false;
app.on("before-quit", (event) => {
  if (gracefulQuitStarted) return;
  event.preventDefault();
  gracefulQuitStarted = true;
  quitting = true;

  globalShortcut.unregisterAll();
  if (tray) {
    tray.destroy();
    tray = null;
  }
  void gracefulQuit();
});

app.on("window-all-closed", () => {
  // NEXUS permanece en la bandeja del sistema.
});
