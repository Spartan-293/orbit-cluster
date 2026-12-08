#!/usr/bin/env bash
# Orbit — instalación de backends de IA en una laptop worker
# Uso: bash install-backends.sh [code|textures|vision|model3d|all]
set -euo pipefail

ROLE="${1:-all}"
MODELS_DIR="${ORBIT_MODELS_DIR:-$HOME/orbit/models}"
mkdir -p "$MODELS_DIR"

echo "==> Instalando backends para: $ROLE"
echo "==> Modelos en: $MODELS_DIR"

install_llama() {
  echo "==> Instalando llama.cpp (CPU/Vulkan)..."
  if command -v cmake >/dev/null 2>&1 && command -v git >/dev/null 2>&1; then
    git clone --depth 1 https://github.com/ggml-org/llama.cpp "$HOME/llama.cpp" 2>/dev/null || true
    cmake -S "$HOME/llama.cpp" -B "$HOME/llama.cpp/build" -DGGML_VULKAN=ON
    cmake --build "$HOME/llama.cpp/build" --config Release -j"$(nproc)"
    echo "    llama-server: $HOME/llama.cpp/build/bin/llama-server"
  else
    echo "    AVISO: cmake/git no disponibles. Instala con: sudo apt install cmake git build-essential"
  fi
}

install_ollama() {
  echo "==> Instalando Ollama..."
  if command -v ollama >/dev/null 2>&1; then
    echo "    Ollama ya instalado"
  else
    curl -fsSL https://ollama.com/install.sh | sh
  fi
}

pull_models() {
  echo "==> Descargando modelos GGUF (Q4_K_M)..."
  local base="https://huggingface.co/bartowski"
  local -a models=(
    "Qwen2.5-Coder-7B-Instruct-GGUF/Qwen2.5-Coder-7B-Instruct-Q4_K_M.gguf"
    "Qwen2.5-VL-3B-Instruct-GGUF/Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf"
  )
  for m in "${models[@]}"; do
    local out="$MODELS_DIR/$(basename "$m")"
    if [ -f "$out" ]; then
      echo "    Ya existe: $(basename "$m")"
      continue
    fi
    echo "    Descargando $(basename "$m") (~4 GB)..."
    curl -fL --retry 3 -o "$out" "$base/$m" || echo "    AVISO: falló $m (descárgalo manualmente)"
  done
}

install_comfy() {
  echo "==> Instalando ComfyUI..."
  git clone --depth 1 https://github.com/comfyanonymous/ComfyUI "$HOME/ComfyUI" 2>/dev/null || true
  python3 -m venv "$HOME/ComfyUI/.venv"
  "$HOME/ComfyUI/.venv/bin/pip" install --quiet -r "$HOME/ComfyUI/requirements.txt"
  echo "    ComfyUI: $HOME/ComfyUI/.venv/bin/python $HOME/ComfyUI/main.py --listen 0.0.0.0 --port 8188"
}

install_tripo() {
  echo "==> Instalando TripoSR (requiere GPU dedicada)..."
  git clone --depth 1 https://github.com/VAST-AI-Research/TripoSR "$HOME/TripoSR" 2>/dev/null || true
  python3 -m venv "$HOME/TripoSR/.venv"
  "$HOME/TripoSR/.venv/bin/pip" install --quiet -e "$HOME/TripoSR"
  echo "    TripoSR instalado. Generación 3D requiere GPU con 6+ GB VRAM."
}

case "$ROLE" in
  code)     install_ollama; pull_models ;;
  vision)   install_ollama; pull_models ;;
  textures) install_comfy ;;
  model3d)  install_tripo ;;
  all)      install_llama; install_ollama; pull_models; install_comfy; install_tripo ;;
  *) echo "Rol desconocido: $ROLE"; exit 1 ;;
esac

echo "==> Backends listos. Edita nodes.json con las rutas reales."
