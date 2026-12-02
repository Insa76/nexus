import { apiFetch } from "./apiClient";
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import "./assistant-layer.css";

type ResourceKey = "users" | "organizations" | "projects" | "tasks" | "documents" | "processes" | "rules" | "reminders" | "executions" | "episodic-memory" | "semantic-memory";
type ResourceItem = Record<string, unknown>;
type ContextSetupStatus = "checking" | "required" | "select" | "ready";

const API = "http://127.0.0.1:8765/api";
const resources: { id: ResourceKey; label: string; endpoint: string; createLabel: string; example: string; editable?: boolean; readOnly?: boolean }[] = [
  { id: "users", label: "Usuarios", endpoint: "/context/users", createLabel: "Crear usuario", example: '{\n  "name": "Nombre",\n  "role": "Responsable"\n}' },
  { id: "organizations", label: "Organizaciones", endpoint: "/context/organizations", createLabel: "Crear organizaciÃ³n", example: '{\n  "name": "Empresa",\n  "industry": "Rubro",\n  "description": "DescripciÃ³n"\n}' },
  { id: "projects", label: "Proyectos", endpoint: "/context/projects", createLabel: "Crear proyecto", example: '{\n  "name": "Proyecto",\n  "organization_id": "ID de organizaciÃ³n"\n}' },
  { id: "tasks", label: "Tareas", endpoint: "/tasks", createLabel: "Crear tarea", example: '{\n  "title": "Nueva tarea",\n  "description": "Detalle",\n  "priority": "normal"\n}', editable: true },
  { id: "documents", label: "Documentos", endpoint: "/documents", createLabel: "Registrar documento", example: '{\n  "name": "Documento.md",\n  "mime_type": "text/markdown",\n  "source": "local:C:/Documentos/Documento.md"\n}' },
  { id: "processes", label: "Procesos", endpoint: "/processes", createLabel: "Crear proceso", example: '{\n  "name": "Proceso",\n  "description": "DescripciÃ³n"\n}', editable: true },
  { id: "rules", label: "Reglas", endpoint: "/rules", createLabel: "Crear regla", example: '{\n  "name": "Regla",\n  "description": "CondiciÃ³n o polÃ­tica"\n}', editable: true },
  { id: "reminders", label: "Recordatorios", endpoint: "/reminders", createLabel: "Programar recordatorio", example: "" },
  { id: "executions", label: "Ejecuciones", endpoint: "/executions", createLabel: "Historial de ejecuciones", example: "", readOnly: true },
  { id: "episodic-memory", label: "Memoria episÃ³dica", endpoint: "/memory/episodes", createLabel: "Memoria episÃ³dica", example: "", readOnly: true },
  { id: "semantic-memory", label: "Memoria semÃ¡ntica", endpoint: "/memory/semantic", createLabel: "Memoria semÃ¡ntica", example: "", readOnly: true },
];

function displayValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "â€”";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function resourceDetail(item: ResourceItem, resource: ResourceKey): string {
  if (resource === "reminders") {
    return `${displayValue(item.trigger_at)} · ${displayValue(item.status)}`;
  }
  return displayValue(item.description ?? item.original_text ?? item.predicate ?? item.status ?? item.trigger_at ?? item.mime_type ?? item.value);
}

function resourceItems(payload: Record<string, unknown>): ResourceItem[] {
  const values = Array.isArray(payload.items)
    ? payload.items
    : Array.isArray(payload.reminders)
      ? payload.reminders
      : [];
  return values.filter((value): value is ResourceItem =>
    value !== null && typeof value === "object" && !Array.isArray(value)
  );
}

function exampleFor(resource: (typeof resources)[number]): string {
  if (resource.id === "reminders") {
    return JSON.stringify({
      message: "Revisar el avance del proyecto",
      trigger_at: new Date(Date.now() + 60 * 60 * 1000).toISOString(),
    }, null, 2);
  }
  return resource.example;
}

export default function AssistantLayer({ initialResource = "tasks" }: { initialResource?: ResourceKey }) {
  const [active, setActive] = useState<ResourceKey>(initialResource);
  const [items, setItems] = useState<ResourceItem[]>([]);
  const [draft, setDraft] = useState(() => exampleFor(resources.find((item) => item.id === initialResource)!));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [setupStatus, setSetupStatus] = useState<ContextSetupStatus>("checking");
  const [profileName, setProfileName] = useState("");
  const [profileRole, setProfileRole] = useState("");
  const [setupBusy, setSetupBusy] = useState(false);

  const selected = useMemo(() => resources.find((item) => item.id === active)!, [active]);

  const refresh = useCallback(async () => {
    setBusy(true);
    setError("");
    try {
      const response = await apiFetch(`${API}${selected.endpoint}`);
      const payload = await response.json();
      if (!response.ok || payload.success === false) throw new Error(payload.message ?? `HTTP ${response.status}`);
      setItems(resourceItems(payload));
    } catch (cause) {
      setItems([]);
      setError(cause instanceof Error ? cause.message : "No se pudo conectar con NEXUS.");
    } finally {
      setBusy(false);
    }
  }, [selected]);

  useEffect(() => {
    let cancelled = false;

    async function checkInitialContext() {
      try {
        const [contextResponse, usersResponse, organizationsResponse] = await Promise.all([
          apiFetch(`${API}/context/active`),
          apiFetch(`${API}/context/users`),
          apiFetch(`${API}/context/organizations`),
        ]);
        const [context, users, organizations] = await Promise.all([
          contextResponse.json(),
          usersResponse.json(),
          organizationsResponse.json(),
        ]);
        if (!contextResponse.ok || context.success === false) {
          throw new Error(context.message ?? `HTTP ${contextResponse.status}`);
        }
        if (!usersResponse.ok || users.success === false) {
          throw new Error(users.message ?? `HTTP ${usersResponse.status}`);
        }
        if (!organizationsResponse.ok || organizations.success === false) {
          throw new Error(organizations.message ?? `HTTP ${organizationsResponse.status}`);
        }
        if (!cancelled) {
          const hasActiveContext = Boolean(context.user_id || context.organization_id);
          const hasUsers = Array.isArray(users.items) && users.items.length > 0;
          const hasOrganizations = Array.isArray(organizations.items) && organizations.items.length > 0;
          const hasProfiles = hasUsers || hasOrganizations;
          setSetupStatus(hasActiveContext ? "ready" : hasProfiles ? "select" : "required");
        }
      } catch (cause) {
        if (!cancelled) {
          setSetupStatus("ready");
          setError(cause instanceof Error ? cause.message : "No se pudo comprobar el contexto inicial.");
        }
      }
    }

    void checkInitialContext();
    return () => { cancelled = true; };
  }, []);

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
          setItems(resourceItems(payload));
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
    setDraft(exampleFor(resource));
    setNotice("");
    setError("");
    setBusy(true);
  }

  async function createInitialProfile(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const name = profileName.trim();
    if (!name) {
      setError("Ingresá tu nombre para configurar el perfil local.");
      return;
    }

    setSetupBusy(true);
    setError("");
    setNotice("");
    let createdUserId: string | null = null;
    try {
      const createResponse = await apiFetch(`${API}/context/users`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, role: profileRole.trim() || undefined }),
      });
      const created = await createResponse.json();
      if (!createResponse.ok || created.success === false || typeof created.item?.id !== "string") {
        throw new Error(created.message ?? `No se pudo crear el perfil (HTTP ${createResponse.status}).`);
      }
      createdUserId = created.item.id;

      const activateResponse = await apiFetch(`${API}/context/activate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user_id: createdUserId, organization_id: null }),
      });
      const activated = await activateResponse.json();
      if (!activateResponse.ok || activated.success === false) {
        throw new Error(activated.message ?? `No se pudo activar el perfil (HTTP ${activateResponse.status}).`);
      }

      setSetupStatus("ready");
      setNotice("Perfil local creado y activado. NEXUS ya puede asociar nuevos recursos a tu contexto.");
      await refresh();
    } catch (cause) {
      if (createdUserId) {
        setSetupStatus("select");
        setActive("users");
      }
      setError(cause instanceof Error ? cause.message : "No se pudo completar la configuración inicial.");
    } finally {
      setSetupBusy(false);
    }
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
    const isReminder = active === "reminders";
    if (selected.readOnly || typeof id !== "string") return;
    if (isReminder && item.status !== "pending") return;
    if (!window.confirm(isReminder ? "Â¿Cancelar este recordatorio?" : "Â¿Eliminar este registro?")) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const response = await apiFetch(`${API}${selected.endpoint}/${encodeURIComponent(id)}`, { method: "DELETE" });
      const payload = await response.json();
      if (!response.ok || payload.success === false) throw new Error(payload.message ?? `HTTP ${response.status}`);
      setNotice(isReminder ? "Recordatorio cancelado." : "Registro eliminado.");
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
      setSetupStatus("ready");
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
        <div><span className="layer-eyebrow">ASSISTANT LAYER</span><h2>GestiÃ³n operativa</h2><p>Contexto, tareas, procesos, reglas, documentos, recordatorios y memoria local de NEXUS.</p></div>
        <button type="button" className="layer-refresh" onClick={() => void refresh()} disabled={busy}>â†» Actualizar</button>
      </div>
      {setupStatus === "required" && <section className="layer-panel layer-onboarding">
        <div className="layer-panel-heading"><h3>Configuración inicial de NEXUS</h3><span>Primer inicio</span></div>
        <p className="layer-muted">Todavía no hay un perfil local. Crealo una vez para que NEXUS pueda asociar procesos, reglas, documentos y recordatorios a tu contexto. Podés agregar una organización y proyectos más adelante.</p>
        <form onSubmit={createInitialProfile}>
          <label>Nombre<input value={profileName} onChange={(event) => setProfileName(event.target.value)} placeholder="Tu nombre" autoComplete="name" required /></label>
          <label>Rol (opcional)<input value={profileRole} onChange={(event) => setProfileRole(event.target.value)} placeholder="Ej.: Administrador" /></label>
          <button type="submit" disabled={setupBusy}>{setupBusy ? "Configurando..." : "Crear y activar perfil local"}</button>
        </form>
      </section>}
      {setupStatus === "select" && <section className="layer-panel layer-onboarding">
        <div className="layer-panel-heading"><h3>Activá tu contexto de trabajo</h3><span>Configuración pendiente</span></div>
        <p className="layer-muted">Hay perfiles guardados, pero no existe una selección activa. Elegí un usuario u organización para habilitar la gestión contextual de procesos, reglas y documentos.</p>
        <div className="layer-onboarding-actions">
          <button type="button" onClick={() => selectResource(resources.find((item) => item.id === "users")!)}>Seleccionar usuario</button>
          <button type="button" onClick={() => selectResource(resources.find((item) => item.id === "organizations")!)}>Seleccionar organización</button>
        </div>
      </section>}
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
              <div className="layer-record-main"><strong>{displayValue(item.title ?? item.name ?? item.action ?? item.subject ?? item.request_text ?? item.objective_id ?? item.message ?? item.id)}</strong><span>{resourceDetail(item, active)}</span><small>{typeof item.id === "string" ? item.id : ""}</small></div>
              <div className="layer-record-actions">
                {(active === "users" || active === "organizations") && <button type="button" className="layer-delete" disabled={busy || typeof item.id !== "string"} onClick={() => void activateContext(item)}>Activar contexto</button>}
                {active === "projects" && <button type="button" className="layer-delete" disabled={busy || typeof item.id !== "string" || typeof item.organization_id !== "string"} onClick={() => void activateContext(item)}>Activar proyecto</button>}
                {active === "documents" && typeof item.artifact_id === "string" && <button type="button" className="layer-delete" disabled={busy} onClick={() => void ingestDocument(item)}>Ingerir</button>}
                {selected.editable && typeof item.status === "string" && <select aria-label="Estado" value={item.status} disabled={busy} onChange={(event) => void updateStatus(item, event.target.value)}>{(active === "tasks" ? ["pending", "in_progress", "completed", "cancelled"] : active === "processes" ? ["pending", "in_progress", "completed", "cancelled"] : ["active", "inactive"]).map((status) => <option key={status} value={status}>{status}</option>)}</select>}
                {!selected.readOnly && <button type="button" className="layer-delete" disabled={busy || (active === "reminders" && item.status !== "pending")} onClick={() => void removeItem(item)}>{active === "reminders" ? "Cancelar" : "Eliminar"}</button>}
              </div>
            </article>)}
          </div>
        </section>
        {!selected.readOnly && <section className="layer-panel layer-create">
          <div className="layer-panel-heading"><h3>{selected.createLabel}</h3></div>
          <p className="layer-muted">IngresÃ¡ los datos como JSON. NEXUS asocia automáticamente el usuario, la organización y el proyecto activos cuando corresponde.</p>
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

