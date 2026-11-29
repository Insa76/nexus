import { apiFetch } from "./apiClient";
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import "./assistant-layer.css";

type ResourceKey = "users" | "organizations" | "projects" | "tasks" | "documents" | "processes" | "rules" | "executions" | "episodic-memory" | "semantic-memory";
type ResourceItem = Record<string, unknown>;

const API = "http://127.0.0.1:8765/api";
const resources: { id: ResourceKey; label: string; endpoint: string; createLabel: string; example: string; editable?: boolean; readOnly?: boolean }[] = [
  { id: "users", label: "Usuarios", endpoint: "/context/users", createLabel: "Crear usuario", example: '{\n  "name": "Nombre",\n  "role": "Responsable"\n}' },
  { id: "organizations", label: "Organizaciones", endpoint: "/context/organizations", createLabel: "Crear organizaciÃ³n", example: '{\n  "name": "Empresa",\n  "industry": "Rubro",\n  "description": "DescripciÃ³n"\n}' },
  { id: "projects", label: "Proyectos", endpoint: "/context/projects", createLabel: "Crear proyecto", example: '{\n  "name": "Proyecto",\n  "organization_id": "ID de organizaciÃ³n"\n}' },
  { id: "tasks", label: "Tareas", endpoint: "/tasks", createLabel: "Crear tarea", example: '{\n  "title": "Nueva tarea",\n  "description": "Detalle",\n  "priority": "normal"\n}', editable: true },
  { id: "documents", label: "Documentos", endpoint: "/documents", createLabel: "Registrar documento", example: '{\n  "name": "Documento.md",\n  "mime_type": "text/markdown",\n  "source": "local:C:/Documentos/Documento.md"\n}' },
  { id: "processes", label: "Procesos", endpoint: "/processes", createLabel: "Crear proceso", example: '{\n  "name": "Proceso",\n  "description": "DescripciÃ³n"\n}', editable: true },
  { id: "rules", label: "Reglas", endpoint: "/rules", createLabel: "Crear regla", example: '{\n  "name": "Regla",\n  "description": "CondiciÃ³n o polÃ­tica"\n}', editable: true },
  { id: "executions", label: "Ejecuciones", endpoint: "/executions", createLabel: "Historial de ejecuciones", example: "", readOnly: true },
  { id: "episodic-memory", label: "Memoria episÃ³dica", endpoint: "/memory/episodes", createLabel: "Memoria episÃ³dica", example: "", readOnly: true },
  { id: "semantic-memory", label: "Memoria semÃ¡ntica", endpoint: "/memory/semantic", createLabel: "Memoria semÃ¡ntica", example: "", readOnly: true },
];

function displayValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "â€”";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

export default function AssistantLayer({ initialResource = "tasks" }: { initialResource?: ResourceKey }) {
  const [active, setActive] = useState<ResourceKey>(initialResource);
  const [items, setItems] = useState<ResourceItem[]>([]);
  const [draft, setDraft] = useState(resources.find((item) => item.id === initialResource)?.example ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const selected = useMemo(() => resources.find((item) => item.id === active)!, [active]);

  const refresh = useCallback(async () => {
    setBusy(true);
    setError("");
    try {
      const response = await apiFetch(`${API}${selected.endpoint}`);
      const payload = await response.json();
      if (!response.ok || payload.success === false) throw new Error(payload.message ?? `HTTP ${response.status}`);
      setItems(Array.isArray(payload.items) ? payload.items : []);
    } catch (cause) {
      setItems([]);
      setError(cause instanceof Error ? cause.message : "No se pudo conectar con NEXUS.");
    } finally {
      setBusy(false);
    }
  }, [selected]);

  // Carga inicial y recarga al cambiar de recurso.
  // Las actualizaciones de estado ocurren al resolverse la peticiÃ³n asÃ­ncrona.
  useEffect(() => {
    let cancelled = false;

    async function loadResource() {
      try {
        const response = await apiFetch(`${API}${selected.endpoint}`);
        const payload = await response.json();

        if (!response.ok || payload.success === false) {
          throw new Error(payload.message ?? `HTTP ${response.status}`);
        }

        if (!cancelled) {
          setItems(Array.isArray(payload.items) ? payload.items : []);
          setError("");
        }
      } catch (cause) {
        if (!cancelled) {
          setItems([]);
          setError(cause instanceof Error ? cause.message : "No se pudo conectar con NEXUS.");
        }
      } finally {
        if (!cancelled) setBusy(false);
      }
    }

    void loadResource();

    return () => {
      cancelled = true;
    };
  }, [selected]);

  function selectResource(resource: (typeof resources)[number]) {
    setActive(resource.id);
    setDraft(resource.example);
    setNotice("");
    setError("");
    setBusy(true);
  }

  async function createItem(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (selected.readOnly) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const body = JSON.parse(draft);
      const response = await apiFetch(`${API}${selected.endpoint}`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      });
      const payload = await response.json();
      if (!response.ok || payload.success === false) throw new Error(payload.message ?? `HTTP ${response.status}`);
      setNotice("Registro guardado correctamente.");
      await refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "No se pudo guardar el registro.");
    } finally { setBusy(false); }
  }

  async function removeItem(item: ResourceItem) {
    const id = item.id;
    if (selected.readOnly || typeof id !== "string" || !window.confirm("Â¿Eliminar este registro?")) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const response = await apiFetch(`${API}${selected.endpoint}/${encodeURIComponent(id)}`, { method: "DELETE" });
      const payload = await response.json();
      if (!response.ok || payload.success === false) throw new Error(payload.message ?? `HTTP ${response.status}`);
      setNotice("Registro eliminado.");
      await refresh();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "No se pudo eliminar."); }
    finally { setBusy(false); }
  }

  async function activateContext(item: ResourceItem) {
    setBusy(true); setError(""); setNotice("");
    try {
      let payload: { user_id: string | null; organization_id: string | null; project_id?: string | null };
      if (active === "users") {
        payload = { user_id: String(item.id), organization_id: typeof item.organization_id === "string" ? item.organization_id : null };
      } else if (active === "organizations") {
        payload = { user_id: null, organization_id: String(item.id) };
      } else {
        const currentResponse = await apiFetch(`${API}/context/active`);
        const current = await currentResponse.json();
        if (!currentResponse.ok || current.success === false) throw new Error(current.message ?? `HTTP ${currentResponse.status}`);
        const keepUser = current.organization_id === item.organization_id && typeof current.user_id === "string";
        payload = {
          user_id: keepUser ? current.user_id : null,
          organization_id: typeof item.organization_id === "string" ? item.organization_id : null,
          project_id: String(item.id),
        };
      }
      const response = await apiFetch(`${API}/context/activate`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
      });
      const result = await response.json();
      if (!response.ok || result.success === false) throw new Error(result.message ?? `HTTP ${response.status}`);
      setNotice(active === "projects"
        ? "Proyecto activo. Las consultas y operaciones cognitivas quedan limitadas a este proyecto."
        : "Contexto cognitivo activo. La identidad y los permisos de ejecuciÃ³n no se modifican automáticamente.");
    } catch (cause) { setError(cause instanceof Error ? cause.message : "No se pudo activar el contexto."); }
    finally { setBusy(false); }
  }

  async function ingestDocument(item: ResourceItem) {
    if (typeof item.id !== "string") return;
    setBusy(true); setError(""); setNotice("");
    try {
      const response = await apiFetch(`${API}/documents/${encodeURIComponent(item.id)}/ingest`, { method: "POST" });
      const payload = await response.json();
      if (!response.ok || payload.success === false) throw new Error(payload.message ?? `HTTP ${response.status}`);
      setNotice("Documento ingerido y contenido persistido.");
      await refresh();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "No se pudo ingerir el documento."); }
    finally { setBusy(false); }
  }

  async function updateStatus(item: ResourceItem, status: string) {
    if (typeof item.id !== "string") return;
    setBusy(true); setError("");
    try {
      const response = await apiFetch(`${API}${selected.endpoint}/${encodeURIComponent(item.id)}`, {
        method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ status }),
      });
      const payload = await response.json();
      if (!response.ok || payload.success === false) throw new Error(payload.message ?? `HTTP ${response.status}`);
      await refresh();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "No se pudo actualizar."); }
    finally { setBusy(false); }
  }

  return (
    <section className="assistant-layer">
      <div className="layer-heading">
        <div><span className="layer-eyebrow">ASSISTANT LAYER</span><h2>GestiÃ³n operativa</h2><p>Contexto, tareas, documentos, procesos, reglas y memoria local de NEXUS.</p></div>
        <button type="button" className="layer-refresh" onClick={() => void refresh()} disabled={busy}>â†» Actualizar</button>
      </div>
      <div className="layer-tabs" role="tablist" aria-label="MÃ³dulos">
        {resources.map((resource) => <button type="button" role="tab" aria-selected={active === resource.id} className={active === resource.id ? "selected" : ""} key={resource.id} onClick={() => selectResource(resource)}>{resource.label}</button>)}
      </div>
      <div className="layer-columns">
        <section className="layer-panel layer-records">
          <div className="layer-panel-heading"><h3>{selected.label}</h3><span>{items.length} registros</span></div>
          {busy && <p className="layer-muted">Actualizandoâ€¦</p>}
          {!busy && items.length === 0 && !error && <p className="layer-muted">TodavÃ­a no hay registros.</p>}
          <div className="layer-record-list">
            {items.map((item, index) => <article className="layer-record" key={String(item.id ?? index)}>
              <div className="layer-record-main"><strong>{displayValue(item.title ?? item.name ?? item.action ?? item.subject ?? item.request_text ?? item.objective_id ?? item.id)}</strong><span>{displayValue(item.description ?? item.original_text ?? item.predicate ?? item.message ?? item.status ?? item.mime_type ?? item.value)}</span><small>{typeof item.id === "string" ? item.id : ""}</small></div>
              <div className="layer-record-actions">
                {(active === "users" || active === "organizations") && <button type="button" className="layer-delete" disabled={busy || typeof item.id !== "string"} onClick={() => void activateContext(item)}>Activar contexto</button>}
                {active === "projects" && <button type="button" className="layer-delete" disabled={busy || typeof item.id !== "string" || typeof item.organization_id !== "string"} onClick={() => void activateContext(item)}>Activar proyecto</button>}
                {active === "documents" && typeof item.artifact_id === "string" && <button type="button" className="layer-delete" disabled={busy} onClick={() => void ingestDocument(item)}>Ingerir</button>}
                {selected.editable && typeof item.status === "string" && <select aria-label="Estado" value={item.status} disabled={busy} onChange={(event) => void updateStatus(item, event.target.value)}>{(active === "tasks" ? ["pending", "in_progress", "completed", "cancelled"] : active === "processes" ? ["pending", "in_progress", "completed", "cancelled"] : ["active", "inactive"]).map((status) => <option key={status} value={status}>{status}</option>)}</select>}
                {!selected.readOnly && <button type="button" className="layer-delete" disabled={busy} onClick={() => void removeItem(item)}>Eliminar</button>}
              </div>
            </article>)}
          </div>
        </section>
        {!selected.readOnly && <section className="layer-panel layer-create">
          <div className="layer-panel-heading"><h3>{selected.createLabel}</h3></div>
          <p className="layer-muted">IngresÃ¡ los datos como JSON. Los identificadores de contexto se pueden copiar desde sus registros.</p>
          <form onSubmit={createItem}>
            <textarea value={draft} onChange={(event) => setDraft(event.target.value)} rows={12} spellCheck={false} aria-label="Datos del registro en JSON" />
            <button type="submit" disabled={busy}>Guardar registro</button>
          </form>
          {active === "documents" && <p className="layer-note">PodÃ©s asociar una ruta local y usar Ingerir. La ingestiÃ³n admite archivos UTF-8 TXT y Markdown. PDF/DOCX todavÃ­a no estÃ¡n habilitados.</p>}
        </section>}
      </div>
      {error && <p className="layer-error" role="alert">{error}</p>}
      {notice && <p className="layer-notice" role="status">{notice}</p>}
    </section>
  );
}

