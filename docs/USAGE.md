# Orbit — Guía de uso

Orbit es el orquestador del cluster de IA local para Oxyden Raid.

## 1. Instalación (en la PC de Godot y en cada laptop)

Con el script (recomendado):

```bash
curl -fsSL https://raw.githubusercontent.com/Spartan-293/orbit-cluster/main/install.sh | bash
```

O manual:

```bash
cd ~/orbit
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

## 1b. Modelos según el hardware del cluster

Antes de elegir modelo, mide cada máquina. En Linux:

```bash
lspci | grep -i vga
free -h
nproc
```

En Windows: `dxdiag`. Luego aplica esta tabla:

| Hardware de la laptop | Rol recomendado | Modelo | RAM aprox. | Velocidad |
| --- | --- | --- | --- | --- |
| 8 GB, GPU integrada (Ryzen/Radeon, Intel HD) | Código | Qwen2.5-Coder-7B Q4_K_M | 4.5 GB | 4–8 tok/s |
| 8 GB, GPU integrada | Visión | Qwen2.5-VL-3B Q4 | 2 GB | 10–18 tok/s |
| 8 GB, GPU integrada | Texturas | SD 1.5 a 512 px | 2–3 GB | 2–8 min/imagen |
| 8 GB, GPU integrada | 3D | No recomendado | — | Horas, baja calidad |
| 8 GB con GPU dedicada 6–8 GB | Texturas | SDXL-Turbo | 6 GB | ~30 s/imagen |
| 8 GB con GPU dedicada 6–8 GB | 3D | TripoSR | 6 GB | 5–15 min |
| 16 GB o más | Código | Qwen2.5-Coder-14B Q4 | 9 GB | 2–4 tok/s |
| 16 GB o más | Código + visión | Qwen3-8B Q4 | 5 GB | 5–10 tok/s |

Reglas:

- El punto dulce es **7B Q4 en 8 GB**: cabe y da ~5 tok/s.
- No repartas un modelo que cabe en una laptop: la red (WiFi mixto) es más lenta que la RAM local.
- Repartir solo compensa si el modelo no entra en una máquina (14B+).
- La HP con calcomanía AMD Radeon 5050 / Ryzen probablemente sea **APU con gráficos integrados**: trátala como integrada hasta confirmar con `lspci`.
- Si dos laptops tienen 8 GB y una tiene 16 GB, pon el 14B en la de 16 GB y deja los 7B en las otras.

## 1c. Backends por modelo

```json
{
  "code": { "kind": "llama", "model": "qwen2.5-coder:7b", "command": "llama-server -m /models/qwen2.5-coder-7b-Q4_K_M.gguf --host 127.0.0.1 --port 8080 -c 4096" },
  "vision": { "kind": "llama", "model": "qwen2.5-vl:3b", "command": "llama-server -m /models/qwen2.5-vl-3b-Q4_K_M.gguf --host 127.0.0.1 --port 8081 -c 4096" }
}
```

Para texturas y 3D, los backends `comfy` y `tripo` apuntan a sus URLs HTTP.

## 2. Configurar IPs

Copia `nodes.example.json` a `nodes.json` y pon las IPs reales:

```bash
cp ~/orbit/nodes.example.json ~/orbit/nodes.json
nano ~/orbit/nodes.json
```

Cada nodo define:
- `id`: nombre corto (laptop1, laptop2, laptop3).
- `host`/`port`: IP y puerto del worker.
- `tasks`: qué tareas acepta (`code`, `textures`, `vision`, `model3d`).
- `backends`: cómo ejecutar cada tarea.

## 3. Arrancar workers (en cada laptop)

```bash
cd ~/orbit
source .venv/bin/activate
orbit worker --node laptop1 --host 0.0.0.0
```

Para apagar el worker automáticamente tras una tarea:

```bash
orbit worker --node laptop1 --host 0.0.0.0 --one-shot
```

## 4. Arrancar el orquestador (PC de Godot)

```bash
cd ~/orbit
source .venv/bin/activate
orbit serve
```

La API queda en `http://<ip-de-la-pc>:8600`.

## 5. Enviar tareas

Desde la CLI:

```bash
orbit submit --kind code --prompt "Escribe un script GDScript para spawn de recursos"
orbit submit --kind textures --prompt "madera oxidada, 512px"
orbit submit --kind vision --prompt "Describe este screenshot" --node laptop3
orbit submit --kind model3d --prompt "barril de madera"

orbit tasks
orbit result <task_id> --wait --timeout 600
orbit logs <task_id>
orbit nodes
orbit cancel <task_id>

# Parámetros del backend (ej. workflow de ComfyUI)
orbit submit --kind textures --prompt "madera" --params '{"workflow": {...}}'
```

Desde OpenCode / cualquier herramienta HTTP:

```bash
curl -X POST http://127.0.0.1:8600/tasks \
  -H 'Content-Type: application/json' \
  -d '{"kind":"code","prompt":"..."}'
```

## 6. Backends soportados

| `kind` en nodes.json | Uso |
| --- | --- |
| `llama` | llama-server con API OpenAI (`/v1/chat/completions`) |
| `comfy` | ComfyUI (`/prompt`) para texturas |
| `tripo` | endpoint propio de generación 3D (`/generate`) |
| `command` | ejecuta un comando y le pasa el prompt por stdin |

## 7. Resultados

- Se guardan en `results/<task_id>.txt`.
- El historial y los eventos están en `orbit.db` (SQLite).
- Reintentos: `max_retries` en `nodes.json`.

## 8. Integración con OpenCode (MCP)

Orbit expone un servidor MCP por stdio con siete herramientas:
`orbit_submit`, `orbit_task`, `orbit_tasks`, `orbit_result`, `orbit_logs`, `orbit_nodes`, `orbit_cancel`.
Todas son asíncronas: no bloquean el event loop. `orbit_submit` acepta `params_json`.

Para conectarlo, añade esto a tu `opencode.json`:

```json
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "servers": {
      "orbit": {
        "type": "local",
        "command": ["/home/raynold/orbit/.venv/bin/orbit", "mcp"],
        "environment": { "ORBIT_URL": "http://127.0.0.1:8600" }
      }
    }
  }
}
```

Con eso, OpenCode puede pedir "genera una textura de madera" y el cluster la ejecuta.

## 8b. Robustez

- El `health` del worker incluye `backends_ready`: si el backend murió, el nodo se descarta.
- `health_url` por backend en `nodes.json` sondea llama-server/ComfyUI/3D antes de enviar.
- Timeout por tarea: `task_timeout` global en `nodes.json` o `timeout` por nodo.
- Reintentos con backoff exponencial (1s, 2s, 4s... máximo 30s).
- `orbit cancel <id>` cancela tareas en cola o en ejecución.
- Tests automáticos: `.github/workflows/tests.yml` corre `tests/test_orbit.py` en cada push.

## 9. Seguridad

Solo LAN de confianza. No exponer el puerto 8600 ni los puertos de workers a internet.
Si quieres un token simple, define `ORBIT_TOKEN` en todas las máquinas. El orquestador
y los workers lo exigen en la cabecera `X-Orbit-Token`. `/health` queda público.

## 10. Instalación de backends

En cada laptop, según su rol:

```bash
bash install-backends.sh code       # Ollama + modelos GGUF Q4
bash install-backends.sh textures   # ComfyUI
bash install-backends.sh vision     # Ollama + modelo VLM
bash install-backends.sh model3d    # TripoSR (requiere GPU dedicada)
bash install-backends.sh all        # todo
```

Los modelos se descargan a `~/orbit/models` (configurable con `ORBIT_MODELS_DIR`).
Requiere `git`, `cmake` y compilador para llama.cpp.

## 11. Variables de entorno

`ORBIT_HOST`, `ORBIT_PORT`, `ORBIT_DB`, `ORBIT_RESULTS_DIR`, `ORBIT_MAX_RETRIES`,
`ORBIT_MAX_CONCURRENT`, `ORBIT_TASK_TIMEOUT` y `ORBIT_TOKEN` sobrescriben `nodes.json`.

## 12. Diagrama

El flujo de una tarea está en `docs/orbit-flow.svg`.

## 13. TUI interactiva

Orbit incluye una interfaz terminal construida con **OpenTUI + React** (Bun):

```bash
orbit tui
```

Requiere Bun 1.3+ en el PATH (`curl -fsSL https://bun.sh/install | bash`).
Las dependencias están en `tui/`; instálalas con `cd tui && bun install`.

Atajos:

| Tecla | Acción |
| --- | --- |
| `J` / `K` | Navegar tareas |
| `N` | Nueva tarea (formulario con tipo y prompt) |
| `C` | Cancelar tarea seleccionada |
| `R` | Refrescar |
| `ESC` | Salir |

La TUI muestra tareas en vivo (estado, nodo, intentos), nodos con disponibilidad,
detalle y logs de la tarea seleccionada, y un formulario para enviar tareas.
Se conecta a `ORBIT_URL` (por defecto `http://127.0.0.1:8600`) y envía
`ORBIT_TOKEN` si está definido.
