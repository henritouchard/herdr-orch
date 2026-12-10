# Backend générique : n'importe quel agent reconnu par Herdr (opencode, cursor, amp, pi, ...).
# ORCH_KIND (ou --backend <kind> sans fichier dédié) donne le --kind Herdr.
# Pas de hooks : orch journalise lui-même les prompts qu'il envoie, puis capture
# l'écran de l'agent quand Herdr le voit revenir à l'état idle/done.
# Limite : ce que tu tapes directement dans l'onglet n'est pas journalisé.
# Pas de reprise de session : orch reopen relance l'agent, qui repart de summary.md.
BACKEND_KIND="${ORCH_KIND:?ORCH_KIND manquant pour le backend générique}"
BACKEND_SETS_ID=0
BACKEND_INSTR=prompt
BACKEND_HOOKS=none

backend_prepare() { :; }
backend_args() { BARGS=(); }
