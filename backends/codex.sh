# Backend Codex CLI.
# Consignes : AGENTS.md lu au premier prompt. Session : id récupéré par le hook.
# Hooks : Codex ne les accepte pas par lancement, ils vont dans ~/.codex/hooks.json
# (inactifs hors d'un onglet orch grâce à ORCH_AGENT). Installer : orch hooks install codex
BACKEND_KIND=codex
BACKEND_SETS_ID=0
BACKEND_INSTR=prompt
BACKEND_HOOKS=global
BACKEND_HOOK_FILE="${CODEX_HOME:-$HOME/.codex}/hooks.json"
BACKEND_HOOK_EVENTS=(UserPromptSubmit Stop)

backend_prepare() { :; }

backend_args() { # <new|resume> <name> <dir> <session-id>
  if [ "$1" = new ]; then BARGS=(); else BARGS=(resume "$4"); fi
}
