# Backend Claude Code.
# Consignes : natif (--append-system-prompt-file AGENTS.md). Session : id choisi par orch.
# Hooks : passés à chaque lancement via --settings, rien n'est écrit dans ~/.claude.
BACKEND_KIND=claude
BACKEND_SETS_ID=1      # orch fixe l'id de session au lancement
BACKEND_INSTR=native   # consignes injectées par la CLI elle-même
BACKEND_HOOKS=native   # journalisation par hooks

backend_prepare() { # <name> <dir>
  local name="$1" dir="$2" coord=""
  [ "$name" = coord ] && coord=1
  jq -n --arg hook "$ORCH_ROOT/hooks/orch-hook" --arg dir "$dir" --arg home "$ORCH_HOME" --arg coord "$coord" '{
    hooks: {
      UserPromptSubmit: [{hooks: [{type: "command", command: $hook}]}],
      Stop:             [{hooks: [{type: "command", command: $hook}]}],
      PreToolUse:       [{matcher: "AskUserQuestion", hooks: [{type: "command", command: $hook}]}],
      PostToolUse:      [{matcher: "AskUserQuestion", hooks: [{type: "command", command: $hook}]}]
    },
    permissions: { allow: (
      ["Read(/" + $dir + "/**)", "Edit(/" + $dir + "/**)", "Write(/" + $dir + "/**)"]
      + (if $coord == "1" then ["Read(/" + $home + "/**)", "Bash(orch:*)"] else [] end)
    ) }
  }' >"$dir/claude-settings.json"
}

backend_args() { # <new|resume> <name> <dir> <session-id>
  BARGS=(--settings "$3/claude-settings.json" --add-dir "$3" -n "$2"
         --append-system-prompt-file "$3/AGENTS.md")
  if [ "$1" = new ]; then BARGS+=(--session-id "$4"); else BARGS+=(--resume "$4"); fi
}
