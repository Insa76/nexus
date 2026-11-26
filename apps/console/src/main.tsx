import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import Assistant from "./Assistant";
import { establishBrowserSession } from "./apiClient";
import "./index.css";

const isAssistant = window.location.pathname === "/assistant";
const rootElement = document.getElementById("root");

if (!rootElement) {
  throw new Error("No se encontró el elemento raíz de NEXUS.");
}

const root = ReactDOM.createRoot(rootElement);

function renderApplication(): void {
  root.render(
    <React.StrictMode>
      {isAssistant ? <Assistant /> : <App />}
    </React.StrictMode>,
  );
}

function renderBootstrapError(error: unknown): void {
  const message = error instanceof Error ? error.message : "No se pudo vincular este navegador con NEXUS.";

  root.render(
    <main style={{ minHeight: "100vh", display: "grid", placeContent: "center", gap: "12px", padding: "24px", background: "#080d12", color: "#dce8ef", fontFamily: "Segoe UI, sans-serif", textAlign: "center" }}>
      <h1 style={{ margin: 0 }}>NEXUS</h1>
      <p role="alert">{message}</p>
      <button type="button" onClick={() => void startApplication()} style={{ padding: "10px 16px", cursor: "pointer" }}>
        Reintentar vinculación
      </button>
    </main>,
  );
}

async function startApplication(): Promise<void> {
  try {
    await establishBrowserSession();
    renderApplication();
  } catch (error) {
    console.error("[NEXUS] No se pudo establecer la sesión del navegador:", error);
    renderBootstrapError(error);
  }
}

void startApplication();
