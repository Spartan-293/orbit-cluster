# Orbit — orquestador de cluster de IA local

[![GitHub](https://img.shields.io/badge/github-Spartan--293%2Forbit--cluster-blue)](https://github.com/Spartan-293/orbit-cluster)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

Orbit reparte tareas (código, texturas, visión, modelado 3D) entre laptops de la
LAN. Cada laptop corre un **worker** con el backend que le toca; Orbit levanta el
proceso, envía la tarea, guarda el resultado en SQLite y en disco, y apaga el worker.

**Repo:** https://github.com/Spartan-293/orbit-cluster

## Instalación (script)

En la PC y en cada laptop:

```bash
curl -fsSL https://raw.githubusercontent.com/Spartan-293/orbit-cluster/main/install.sh | bash
```

O, si ya clonaste el repo: `bash install.sh`.

El script clona/actualiza en `~/orbit`, crea `.venv`, instala dependencias y
genera `nodes.json` desde el ejemplo si no existe.

## Instalación manual

```bash
cd ~/orbit
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

## Estructura

```
orbit/
  config.py       # carga nodes.json y ajustes
  db.py           # SQLite: tareas, reintentos, resultados
  models.py       # esquemas Pydantic
  worker.py       # servidor HTTP que corre en cada laptop
  server.py       # API HTTP del orquestador + bucle de despacho
  cli.py          # comandos orbit
  backends/       # adaptadores de llama.cpp, ComfyUI, TripoSR
  nodes.json      # IPs fijas y capacidades de cada laptop
```

## Puesta en marcha

1. Copia `nodes.example.json` a `nodes.json` y pon las IPs de tus laptops.
2. En cada laptop, arranca el worker con `orbit-worker --node <id>`.
3. En la PC de Godot, arranca el orquestador con `orbit serve`.
4. Envía tareas con `orbit submit ...` o desde OpenCode vía la API HTTP.

## Seguridad

Solo para LAN de confianza. No exponer al exterior.
