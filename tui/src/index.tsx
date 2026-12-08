import { createCliRenderer } from "@opentui/core";
import { createRoot, useKeyboard, useRenderer } from "@opentui/react";
import { useEffect, useState, useCallback } from "react";

const API = process.env.ORBIT_URL || "http://127.0.0.1:8600";
const TOKEN = process.env.ORBIT_TOKEN || "";
const HEADERS: Record<string, string> = TOKEN ? { "X-Orbit-Token": TOKEN } : {};

interface Task {
  id: string;
  status: string;
  kind: string;
  node: string | null;
  result: string | null;
  error: string | null;
  attempts: number;
}

interface NodeInfo {
  id: string;
  host: string;
  port: number;
  tasks: string[];
  busy: boolean;
}

interface EventItem {
  level: string;
  message: string;
  at: string;
}

const KINDS = ["code", "textures", "vision", "model3d"] as const;
type Kind = (typeof KINDS)[number];

const STATUS_COLOR: Record<string, string> = {
  queued: "#c4a35a",
  running: "#6fb3d2",
  done: "#7fc08a",
  failed: "#d96a6a",
  cancelled: "#9aa0a6",
};

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers);
  headers.set("Content-Type", "application/json");
  for (const [k, v] of Object.entries(HEADERS)) headers.set(k, v);
  const res = await fetch(API + path, { ...init, headers });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return (await res.json()) as T;
}

function statusBadge(status: string): string {
  const icon: Record<string, string> = {
    queued: "◷", running: "●", done: "✓", failed: "✗", cancelled: "⊘",
  };
  return `${icon[status] || "?"} ${status.toUpperCase()}`;
}

function App() {
  const renderer = useRenderer();
  const [tasks, setTasks] = useState<Task[]>([]);
  const [nodes, setNodes] = useState<NodeInfo[]>([]);
  const [selected, setSelected] = useState(0);
  const [detail, setDetail] = useState<EventItem[]>([]);
  const [toast, setToast] = useState("");
  const [compose, setCompose] = useState(false);
  const [kind, setKind] = useState<Kind>("code");
  const [prompt, setPrompt] = useState("");
  const [connected, setConnected] = useState(false);

  const refresh = useCallback(async () => {
    try {
      const [t, n] = await Promise.all([
        api<Task[]>("/tasks?limit=30"),
        api<NodeInfo[]>("/nodes"),
      ]);
      setTasks(t);
      setNodes(n);
      setConnected(true);
    } catch {
      setConnected(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
    const id = setInterval(() => void refresh(), 1500);
    return () => clearInterval(id);
  }, [refresh]);

  useEffect(() => {
    const task = tasks[selected];
    if (!task) { setDetail([]); return; }
    api<EventItem[]>(`/tasks/${task.id}/events`)
      .then(setDetail)
      .catch(() => setDetail([]));
  }, [selected, tasks]);

  const submit = useCallback(async () => {
    if (!prompt.trim()) return;
    try {
      const r = await api<{ id: string }>("/tasks", {
        method: "POST",
        body: JSON.stringify({ kind, prompt }),
      });
      setToast(`Encolada ${r.id.slice(0, 8)}`);
      setPrompt("");
      setCompose(false);
      void refresh();
    } catch (e) {
      setToast(`Error: ${(e as Error).message}`);
    }
  }, [kind, prompt, refresh]);

  const cancel = useCallback(async () => {
    const task = tasks[selected];
    if (!task || ["done", "failed", "cancelled"].includes(task.status)) return;
    await api(`/tasks/${task.id}/cancel`, { method: "POST", body: "{}" }).catch(() => {});
    setToast("Cancelada");
    void refresh();
  }, [tasks, selected, refresh]);

  useKeyboard((key) => {
    if (key.name === "escape") {
      if (compose) { setCompose(false); return; }
      renderer.destroy();
      return;
    }
    if (compose) return;
    if (key.name === "j" || key.name === "down") {
      setSelected((s) => Math.min(s + 1, Math.max(0, tasks.length - 1)));
    } else if (key.name === "k" || key.name === "up") {
      setSelected((s) => Math.max(s - 1, 0));
    } else if (key.name === "n") {
      setCompose(true);
    } else if (key.name === "c") {
      void cancel();
    } else if (key.name === "r") {
      void refresh();
    }
  });

  return (
    <box flexDirection="column" width="100%" height="100%" backgroundColor="#10141a">
      {/* Header */}
      <box height={3} flexDirection="row" alignItems="center" paddingLeft={1} backgroundColor="#1b222c">
        <text fg="#e8792b" attributes={1}>ORBIT</text>
        <text fg="#6b7a88">  cluster de IA local</text>
        <box flexGrow={1} />
        <text fg={connected ? "#7fc08a" : "#d96a6a"}>
          {connected ? "● CONECTADO" : "○ SIN CONEXIÓN"}
        </text>
        <text fg="#6b7a88">  ESC salir</text>
      </box>

      <box flexDirection="row" flexGrow={1} minHeight={0}>
        {/* Tasks */}
        <box width="48%" flexDirection="column" border borderColor="#2b3441" title="TAREAS" titleColor="#9aa7b2">
          <box height={1} paddingLeft={1} paddingRight={1} flexDirection="row" backgroundColor="#161c24">
            <text fg="#6b7a88">ID      </text>
            <text fg="#6b7a88">TIPO     </text>
            <text fg="#6b7a88">ESTADO    </text>
            <text fg="#6b7a88">NODO / INTENTOS</text>
          </box>
          <scrollbox flexGrow={1} paddingLeft={1}>
            {tasks.map((t, i) => (
              <box
                key={t.id}
                height={1}
                flexDirection="row"
                backgroundColor={i === selected ? "#26303c" : i % 2 ? "#141921" : "#10141a"}
              >
                <text fg={i === selected ? "#ffffff" : "#9aa7b2"}>{t.id.slice(0, 6).padEnd(7)}</text>
                <text fg="#8b9aa8">{t.kind.slice(0, 8).padEnd(9)}</text>
                <text fg={STATUS_COLOR[t.status] || "#9aa7b2"}>{statusBadge(t.status).slice(0, 10).padEnd(11)}</text>
                <text fg="#6b7a88">{(t.node || "-").slice(0, 9).padEnd(10)}{t.attempts}</text>
              </box>
            ))}
            {tasks.length === 0 && <text fg="#6b7a88">Sin tareas. Pulsa N para enviar una.</text>}
          </scrollbox>
        </box>

        {/* Right column */}
        <box flexDirection="column" flexGrow={1} paddingLeft={1}>
          {/* Nodes */}
          <box height={8} flexDirection="column" border borderColor="#2b3441" title="NODOS" titleColor="#9aa7b2">
            <box flexDirection="row" paddingLeft={1} height={1}>
              <text fg="#6b7a88">ID       HOST:PUERTO        TAREAS              ESTADO</text>
            </box>
            {nodes.map((n) => (
              <box key={n.id} flexDirection="row" paddingLeft={1} height={1}>
                <text fg="#e6e9ec">{n.id.padEnd(9)}</text>
                <text fg="#8b9aa8">{`${n.host}:${n.port}`.padEnd(19)}</text>
                <text fg="#8b9aa8">{n.tasks.join(",").padEnd(19)}</text>
                <text fg={n.busy ? "#c4a35a" : "#7fc08a"}>{n.busy ? "OCUPADO" : "LIBRE"}</text>
              </box>
            ))}
            {nodes.length === 0 && <text fg="#6b7a88" paddingLeft={1}>Sin nodos configurados</text>}
          </box>

          {/* Detail / logs */}
          <box flexGrow={1} flexDirection="column" border borderColor="#2b3441" title="DETALLE Y LOGS" titleColor="#9aa7b2">
            <box height={1} paddingLeft={1}>
              <text fg="#8b9aa8">
                {tasks[selected]
                  ? `${tasks[selected].id}  ${tasks[selected].kind}  ${tasks[selected].status}`
                  : "Selecciona una tarea con J / K"}
              </text>
            </box>
            <scrollbox flexGrow={1} paddingLeft={1}>
              {detail.map((e, i) => (
                <text key={i} fg={e.level === "WARN" ? "#c4a35a" : "#8b9aa8"}>
                  {e.at.slice(11, 19)} [{e.level}] {e.message}
                </text>
              ))}
              {detail.length === 0 && <text fg="#6b7a88">Sin eventos</text>}
            </scrollbox>
          </box>
        </box>
      </box>

      {/* Compose */}
      {compose && (
        <box height={7} flexDirection="column" border borderColor="#e8792b" title="NUEVA TAREA" titleColor="#e8792b" paddingLeft={1}>
          <box flexDirection="row" height={1}>
            <text fg="#6b7a88">TIPO (Tab): </text>
            {KINDS.map((k) => (
              <text key={k} fg={k === kind ? "#e8792b" : "#6b7a88"}>{` ${k} `}</text>
            ))}
          </box>
          <input
            value={prompt}
            onChange={setPrompt}
            placeholder="Escribe el prompt de la tarea..."
            focused
            width={80}
          />
          <text fg="#6b7a88">Enter enviar · Tab cambiar tipo · ESC cancelar</text>
        </box>
      )}

      {/* Footer */}
      <box height={1} flexDirection="row" paddingLeft={1} backgroundColor="#1b222c">
        <text fg="#6b7a88">J/K navegar  N nueva  C cancelar  R refrescar  ESC salir</text>
        <box flexGrow={1} />
        <text fg={toast.startsWith("Error") ? "#d96a6a" : "#7fc08a"}>{toast}</text>
      </box>
    </box>
  );
}

const renderer = await createCliRenderer();
createRoot(renderer).render(<App />);
