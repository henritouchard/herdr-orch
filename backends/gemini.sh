# Backend Gemini CLI.
# Consignes : AGENTS.md lu au premier prompt. Session : id récupéré par le hook.
# Hooks BeforeAgent / AfterAgent dans ~/.gemini/settings.json (inactifs hors orch).
# Installer : orch hooks install gemini
BACKEND_KIND=gemini
BACKEND_SETS_ID=0
BACKEND_INSTR=prompt
BACKEND_HOOKS=global
BACKEND_HOOK_FILE="$HOME/.gemini/settings.json"
BACKEND_HOOK_EVENTS=(BeforeAgent AfterAgent)

backend_prepare() { :; }

backend_args() { # <new|resume> <name> <dir> <session-id>
  if [ "$1" = new ]; then BARGS=(); else BARGS=(--resume "$4"); fi
}
