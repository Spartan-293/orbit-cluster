# Orbit — Guía de uso

Orbit es el orquestador del cluster de IA local para Oxyden Raid.

## 1. Instalación (en la PC de Godot y en cada laptop)

```bash
cd ~/orbit
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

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
orbit result <task_id> --wait
orbit logs <task_id>
orbit nodes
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

Orbit expone un servidor MCP por stdio con seis herramientas:
`orbit_submit`, `orbit_task`, `orbit_tasks`, `orbit_result`, `orbit_logs`, `orbit_nodes`.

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

## 9. Seguridad

Solo LAN de confianza. No exponer el puerto 8600 ni los puertos de workers a internet.
