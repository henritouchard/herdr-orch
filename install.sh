#!/usr/bin/env bash
# Installe orch : lien symbolique dans ~/.local/bin et vérification des dépendances.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN="${BIN_DIR:-$HOME/.local/bin}"
mkdir -p "$BIN"
chmod +x "$ROOT/bin/orch" "$ROOT/hooks/orch-hook"
ln -sf "$ROOT/bin/orch" "$BIN/orch"
echo "orch → $BIN/orch"
for c in herdr jq; do
  command -v "$c" >/dev/null || echo "⚠ $c introuvable dans le PATH"
done
case ":$PATH:" in *":$BIN:"*) ;; *) echo "⚠ ajoute $BIN à ton PATH";; esac
echo "CLI d'agents trouvées : $(for c in claude codex gemini opencode; do command -v $c >/dev/null && printf '%s ' $c; done)"
echo "Ensuite : « orch hooks install codex|gemini » si tu les utilises, puis « orch init » dans un projet."
