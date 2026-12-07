#!/usr/bin/env bash
# Orbit — instalación automática
# Uso: curl -fsSL https://raw.githubusercontent.com/Spartan-293/orbit-cluster/main/install.sh | bash
#   o:  bash install.sh
set -euo pipefail

REPO="https://github.com/Spartan-293/orbit-cluster.git"
DEST="${ORBIT_DIR:-$HOME/orbit}"

echo "==> Orbit: instalando en $DEST"
command -v python3 >/dev/null 2>&1 || { echo "ERROR: python3 no encontrado"; exit 1; }
command -v git >/dev/null 2>&1 || { echo "ERROR: git no encontrado"; exit 1; }

if [ -d "$DEST/.git" ]; then
  echo "==> Repo ya existe, actualizando..."
  git -C "$DEST" pull --ff-only || echo "AVISO: no se pudo actualizar (cambios locales)"
else
  git clone "$REPO" "$DEST"
fi

cd "$DEST"

if [ ! -x .venv/bin/python ]; then
  echo "==> Creando entorno virtual..."
  python3 -m venv .venv
fi

echo "==> Instalando dependencias..."
.venv/bin/pip install --quiet --upgrade pip
.venv/bin/pip install --quiet -e .

if [ ! -f nodes.json ]; then
  cp nodes.example.json nodes.json
  echo "==> Creado nodes.json desde el ejemplo (edítalo con tus IPs)"
fi

echo
echo "==> Orbit instalado."
echo "    Activa el entorno:  source $DEST/.venv/bin/activate"
echo "    Arranca orquestador: orbit serve"
echo "    Arranca worker:      orbit worker --node laptop1 --host 0.0.0.0"
echo "    Guía:                $DEST/docs/USAGE.md"
