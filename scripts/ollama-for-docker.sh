#!/usr/bin/env bash
# Let the JuStAI core container reach the host's Ollama: bind it to the Docker bridge IP.
set -euo pipefail
sudo mkdir -p /etc/systemd/system/ollama.service.d
printf '[Unit]\nAfter=docker.service\n\n[Service]\nEnvironment="OLLAMA_HOST=172.17.0.1:11434"\n' \
  | sudo tee /etc/systemd/system/ollama.service.d/justai.conf
sudo systemctl daemon-reload
sudo systemctl restart ollama
sleep 3
ss -ltn | grep 11434
