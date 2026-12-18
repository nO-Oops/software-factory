#!/usr/bin/env bash
# Parcours de bout en bout de la Software Factory V1 (jalon E5).
#
# Prérequis : un serveur lancé, par exemple avec une configuration isolée —
#   SOFTWARE_FACTORY_CONFIG=/tmp/mafiche.yaml .venv/bin/uvicorn \
#       orchestrator.api.main:app --port 8123
#
# Usage : ./scripts/e2e_demo.sh [BASE_URL]   (défaut : http://127.0.0.1:8123)
# Chaque étape vérifie le code HTTP attendu ; le script sort en échec si une
# étape ko. Les charges JSON sont assemblées en guillemets simples pour rester
# correctes sous bash 3.2 (macOS) comme sous bash 5.
set -u

BASE="${1:-http://127.0.0.1:8123}"
API="$BASE/api/v1"
ID="demo-$(date +%s)"
CORPS_TEMP="$(mktemp)"
trap 'rm -f "$CORPS_TEMP"' EXIT

PASS=0
FAIL=0

verifier() { # $1 libellé, $2 code attendu, $3 code obtenu
  if [ "$2" = "$3" ]; then
    PASS=$((PASS + 1))
    printf 'OK   %-52s (%s)\n' "$1" "$3"
  else
    FAIL=$((FAIL + 1))
    printf 'KO   %-52s (attendu %s, reçu %s)\n' "$1" "$2" "$3"
    printf '     corps : %s\n' "$(head -c 220 "$CORPS_TEMP")"
  fi
}

code() { # exécute curl, retourne le code HTTP, garde le corps dans $CORPS_TEMP
  curl -s -o "$CORPS_TEMP" -w '%{http_code}' "$@"
}

ENTETE='Content-Type: application/json'

# Charges JSON : concaténation en guillemets simples — immune aux pièges
# d'imbrication de guillemets dans les substitutions de commande.
CHARGE_CREATION='{"id":"'"$ID"'","name":"Projet démo"}'
CHARGE_DOUCLON='{"id":"'"$ID"'","name":"Doublon"}'
CHARGE_DESCRIPTION='{"description":"mise à jour démo"}'
CHARGE_ACTIF='{"target":"active"}'
CHARGE_BROUILLON='{"target":"draft"}'

verifier "Santé de l'API"                200 "$(code "$BASE/health")"
verifier "Création du projet $ID"        201 "$(code -X POST "$API/projects" -H "$ENTETE" -d "$CHARGE_CREATION")"
verifier "Identifiant doublon refusé"    409 "$(code -X POST "$API/projects" -H "$ENTETE" -d "$CHARGE_DOUCLON")"
verifier "Liste paginée"                 200 "$(code "$API/projects?limit=10")"
verifier "Consultation du détail"        200 "$(code "$API/projects/$ID")"
verifier "Modification description"      200 "$(code -X PATCH "$API/projects/$ID" -H "$ENTETE" -d "$CHARGE_DESCRIPTION")"
verifier "Passage en actif"              200 "$(code -X POST "$API/projects/$ID/status" -H "$ENTETE" -d "$CHARGE_ACTIF")"
verifier "Transition active→draft KO"    409 "$(code -X POST "$API/projects/$ID/status" -H "$ENTETE" -d "$CHARGE_BROUILLON")"
verifier "Archivage"                     200 "$(code -X POST "$API/projects/$ID/archive")"
verifier "Restauration refusée (D1)"     409 "$(code -X POST "$API/projects/$ID/status" -H "$ENTETE" -d "$CHARGE_BROUILLON")"
verifier "Historique d'audit"            200 "$(code "$API/projects/$ID/history")"
verifier "Contrôle d'intégrité"          200 "$(code "$API/integrity")"

echo "-----"
echo "Dernier corps reçu (extrait) : $(head -c 140 "$CORPS_TEMP")…"
echo "Résultat : $PASS succès, $FAIL échec(s)"
[ "$FAIL" -eq 0 ]