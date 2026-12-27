"""Graphe des transitions (§3.6) — arcs configurés, interdictions, graphe effectif.

Conformément à la décision D13 (ADR-013), la configuration porte un **graphe** de
transitions et non une liste ordonnée : le parcours nominal (§3.2) résulte des arcs,
et une évolution de parcours se configure par les arcs, non par un rang. La
représentation retenue en conception (décision D44, validée le 2026-12-21) :

- liste close d'arcs ``[from, to]`` sur les nœuds du catalogue (§3.1), plus la liste
  des étapes activées ; ``completed``, ``blocked`` et ``cancelled`` sont des nœuds
  **structurels** gérés par le code — jamais présents dans la configuration ;
- les sept interdictions du §3.6 sont des **invariants code** : la validation de
  configuration rejette tout arc interdit (défense en profondeur — une configuration
  invalide bloque le démarrage, doctrine D7) ;
- le **graphe effectif** se dérive : sous-graphe induit par les étapes activées,
  voisines reliées directement quand une étape intermédiaire est désactivée
  (compression des sauts, y compris les désactivations consécutives), ``blocked``
  hors chaîne.

Lecture des arcs autorisés en configuration :

- les arcs d'avancement doivent être nominaux (§3.2/§3.3) — tout arc d'avancement
  supplémentaire contournerait une étape activée (interdiction 4 : « le saut n'existe
  que par désactivation ») ;
- les arcs arrière entre étapes d'exécution sont admis : une modification du graphe
  « peut provoquer un retour vers une étape antérieure » (§3.5) — c'est une mutation
  du graphe, pas une transition d'exécution (interdiction 2) ;
- entre positions d'entrée, seul l'arc de décision ``backlog → ready`` existe
  (§3.6 « Entrées », D14) ; aucun arc ne cible ``backlog`` (arrivée par dépôt, §4.1).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from orchestrator.features.positions import (
    CHAINE_COMPRESSION,
    ETAPES_EXECUTION,
    POSITIONS_ENTREE,
    POSITIONS_STRUCTURELLES,
    Position,
)


@dataclass(frozen=True, order=True)
class Arc:
    """Une transition autorisée : ``source → cible`` (immuable, ordonnée)."""

    source: Position
    cible: Position


#: Arcs par défaut — parcours nominal (§3.2), boucle de correction (§3.3) et arc
#: de décision manuelle ``backlog → ready`` (D14). L'arc ``delivery → completed``
#: est structurel (verrou humain, D17) : géré par le code, jamais en configuration.
ARCS_PAR_DEFAUT: tuple[Arc, ...] = (
    Arc(Position.BACKLOG, Position.READY),  # décision explicite (§4.2, D14)
    Arc(Position.READY, Position.ANALYSIS),  # élection §5.1/§5.2
    Arc(Position.ANALYSIS, Position.SPECIFICATIONS),  # validation de analysis
    Arc(Position.SPECIFICATIONS, Position.ARCHITECTURE),  # validation de specifications
    Arc(Position.ARCHITECTURE, Position.DEVELOPMENT),  # validation de architecture
    Arc(Position.DEVELOPMENT, Position.TEST),  # validation de development
    Arc(Position.TEST, Position.DELIVERY),  # test concluant (§3.6)
    Arc(Position.TEST, Position.CORRECTION),  # test non concluant (§3.3)
    Arc(Position.CORRECTION, Position.TEST),  # retour obligatoire (§3.3)
)

#: Ordre utilisé pour apprécier « étape antérieure » (arcs arrière, §3.5) : la chaîne
#: nominale avec ``correction`` en embranchement après ``test``. Cet ordre ne sert
#: qu'aux arcs ; les arcs d'avancement sont validés contre la liste blanche nominale.
_ORDRE: dict[Position, int] = {
    Position.BACKLOG: 0,
    Position.READY: 1,
    Position.ANALYSIS: 2,
    Position.SPECIFICATIONS: 3,
    Position.ARCHITECTURE: 4,
    Position.DEVELOPMENT: 5,
    Position.TEST: 6,
    Position.CORRECTION: 7,
    Position.DELIVERY: 8,
}

#: Arcs d'avancement nominaux entre étapes d'exécution (§3.2/§3.3) — tout autre
#: arc d'avancement est un contournement d'étape (interdiction 4).
_ARCS_AVANCE_NOMINAUX: frozenset[tuple[Position, Position]] = frozenset(
    {
        (Position.READY, Position.ANALYSIS),
        (Position.ANALYSIS, Position.SPECIFICATIONS),
        (Position.SPECIFICATIONS, Position.ARCHITECTURE),
        (Position.ARCHITECTURE, Position.DEVELOPMENT),
        (Position.DEVELOPMENT, Position.TEST),
        (Position.TEST, Position.DELIVERY),
        (Position.TEST, Position.CORRECTION),
    }
)

#: Positions pouvant être conduites en ``blocked`` (§3.6 « Mouvements vers blocked ») :
#: les sept étapes d'exécution — échec fonctionnel hors ``test`` (depuis l'étape
#: courante), refus humain en ``delivery``, désactivation d'une étape occupée.
ORIGINES_BLOCAGE: tuple[Position, ...] = ETAPES_EXECUTION


def depuis_paires(pairs: Iterable[tuple[Position, Position]]) -> tuple[Arc, ...]:
    """Convertit des paires ``(source, cible)`` en arcs (entrée de configuration)."""
    return tuple(Arc(source, cible) for source, cible in pairs)


def motifs_validation_arcs(arcs: Iterable[Arc]) -> list[str]:
    """Validation de configuration (D44) — motifs d'arcs interdits, liste vide si conforme.

    Rejette : nœuds structurels en configuration (D44), arcs ciblant ``backlog`` ou
    ``ready`` hors arc de décision (D14), l'interdiction 1 (``correction → delivery``,
    jamais), les arcs ``X → X`` (invariant de conception — un mouvement vers soi-même
    n'est pas une transition), les contournements d'étape (interdiction 4), les arcs
    sortants de ``delivery`` (seul ``delivery → completed`` existe — verrou humain
    structurel, D17), les arcs arrière formant un cycle autre que ``correction → test``
    (D48/ADR-048 — seul cycle exécutable : ``test ↔ correction``, §3.3) et les
    doublons. Les motifs sont formulés pour le journal de démarrage (doctrine D7).
    """
    motifs: list[str] = []
    vus: set[Arc] = set()

    def _ajouter(motif: str) -> None:
        if motif not in motifs:
            motifs.append(motif)

    for arc in arcs:
        etiquette = f"{arc.source} → {arc.cible}"

        if arc in vus:
            _ajouter(f"arc {etiquette} : en double")
        vus.add(arc)

        if arc.source is arc.cible:
            _ajouter(f"arc {etiquette} : X → X n'est pas une transition (invariant de conception)")

        est_structurel = False
        for position, role in ((arc.source, "source"), (arc.cible, "cible")):
            if position in POSITIONS_STRUCTURELLES:
                est_structurel = True
                _ajouter(
                    f"arc {etiquette} : « {position} » ({role}) est un nœud structurel — "
                    "jamais dans la configuration (D44)"
                )
        if est_structurel:
            # Arc structurel rejeté en bloc : les contrôles d'entrée et les
            # interdictions ne s'appliquent qu'aux nœuds du catalogue.
            continue

        if arc.cible is Position.BACKLOG:
            _ajouter(
                f"arc {etiquette} : aucun arc ne cible backlog — l'arrivée dans le "
                "workflow n'est pas un arc (§3.6 Entrées)"
            )
        if arc.source is Position.BACKLOG and arc.cible is not Position.READY:
            _ajouter(
                f"arc {etiquette} : depuis backlog, seul l'arc de décision vers ready "
                "existe (§3.6 Entrées, D14)"
            )
        if arc.cible is Position.READY and arc.source is not Position.BACKLOG:
            _ajouter(
                f"arc {etiquette} : ready s'atteint par décision explicite depuis backlog "
                "ou dépôt direct — aucun autre arc n'y cible (§3.6, D14)"
            )

        if arc.source is Position.DELIVERY:
            _ajouter(
                f"arc {etiquette} : aucun arc sortant de delivery en configuration — seul "
                "delivery → completed existe (verrou humain structurel, D17)"
            )

        if arc == Arc(Position.CORRECTION, Position.DELIVERY):
            _ajouter(f"arc {etiquette} : interdiction 1 — correction → delivery jamais (§3.3)")
        elif (
            arc.source is not Position.BACKLOG  # backlog → ready : décision D14, hors avancement
            and _ORDRE[arc.cible] > _ORDRE[arc.source]
            and (arc.source, arc.cible) not in _ARCS_AVANCE_NOMINAUX
        ):
            _ajouter(
                f"arc {etiquette} : interdiction 4 — contournement d'étape ; le saut "
                "n'existe que par désactivation (§3.4/§3.6)"
            )

        # D48/ADR-048 — un arc vers une étape antérieure crée un cycle ; seul le
        # retour obligatoire correction → test (§3.3) est exécutable.
        if (
            _ORDRE[arc.cible] < _ORDRE[arc.source]
            and arc != Arc(Position.CORRECTION, Position.TEST)
        ):
            _ajouter(
                f"arc {etiquette} : arc arrière interdit — cycle non exécutable ; seul "
                "cycle admis : test ↔ correction (§3.3, D48)"
            )
    return motifs


def construire_graphe_effectif(
    etapes_activees: Iterable[Position], arcs: Iterable[Arc]
) -> frozenset[Arc]:
    """§3.6 — sous-graphe induit par les étapes activées + compression des sauts.

    Les arcs configurés dont une extrémité est désactivée disparaissent ; les étapes
    désactivées sont sautées et leurs voisines reliées directement (des désactivations
    consécutives compriment la chaîne). ``ready`` sert d'ancre gauche permanente
    (position d'entrée jamais désactivée, D44). ``blocked`` est hors chaîne : il ne
    participe ni au saut ni à la compression (§3.6) ; ``correction``, embranchement
    de ``test``, ne se comprime pas — ses arcs ne survivent que si ses deux
    extrémités sont activées. Les arcs structurels (``blocked``, ``cancelled``,
    ``completed``) sont ajoutés par le code aux jalons E10.2/E10.5, jamais dérivés
    d'ici.
    """
    activees = set(etapes_activees) | POSITIONS_ENTREE  # entrées jamais désactivées (D44)

    def _actif(position: Position) -> bool:
        return position in activees

    effectif = {arc for arc in arcs if _actif(arc.source) and _actif(arc.cible)}

    chaine = CHAINE_COMPRESSION
    indice = 0
    while indice < len(chaine):
        if not _actif(chaine[indice]):  # ready est toujours actif : l'ancre ne saute jamais
            fin = indice
            while fin < len(chaine) and not _actif(chaine[fin]):
                fin += 1
            if indice > 0 and fin < len(chaine):
                # Voisines reliées directement : ancre avant → ancre après.
                effectif.add(Arc(chaine[indice - 1], chaine[fin]))
            indice = fin if fin > indice else indice + 1
        else:
            indice += 1

    return frozenset(effectif)


def voisins(graphe: Iterable[Arc], position: Position) -> frozenset[Position]:
    """Cibles des arcs sortants d'une position — helper pour les jalons E10.5+."""
    return frozenset(arc.cible for arc in graphe if arc.source is position)


#: Positions fermantes hors enchaînement d'exécution — jamais des successeurs d'étape.
_FERMETURES = frozenset({Position.BLOCKED, Position.CANCELLED})


def successeurs_effectifs(graphe: Iterable[Arc], position: Position) -> frozenset[Position]:
    """Successeurs d'une position dans le graphe effectif, hors ``blocked``/``cancelled``."""
    return voisins(graphe, position) - _FERMETURES


def successeur_de_succes(graphe: Iterable[Arc], etape: Position) -> Position | None:
    """Unique successeur d'une étape en cas de validation réussie.

    Pour ``test``, la branche « non concluant » (``test → correction``, §3.3) est
    exclue : le succès suit l'unique autre successeur effectif du graphe (jamais un
    codage en dur — P1-02/ADR-048). Retourne ``None`` si ce successeur est absent ou
    non unique : une configuration exécutable garantit l'unicité
    (``motifs_graphe_inexecutable``), ``None`` ne subsiste qu'en défense en profondeur.
    """
    cibles = successeurs_effectifs(graphe, etape)
    if etape is Position.TEST:
        cibles = cibles - {Position.CORRECTION}
    return next(iter(cibles)) if len(cibles) == 1 else None


def prochaine_etape(etape: Position, valide: bool, graphe: Iterable[Arc]) -> Position | None:
    """Cible unique d'une étape validée — règle de routage de ``test`` (D49/ADR-049).

    Règle métier explicite (§3.3, spécification rév. 0.26) :

    - **test concluant** (verdict déterministe ``valide`` — Recipe conclue, livrable
      présent, exigences gelées disponibles, §7.1/D30) : le succès suit l'unique
      successeur effectif hors ``correction`` (``test → delivery`` dans le graphe par
      défaut) — jamais un codage en dur ;
    - **correction nécessaire** (``valide`` faux en ``test``) : ``correction`` lorsque
      l'arc effectif ``test → correction`` existe (§3.3, boucle obligatoire) ; sans
      ``correction`` activée, aucune cible — échec fonctionnel → ``blocked`` (§8.4) ;
    - **hors test** : succès → unique successeur effectif ; échec → aucune cible
      (``blocked``, §8.4) ; ``delivery`` ne produit aucune cible (ancre humaine D17 :
      le workflow déplace vers ``completed`` après approbation, §7.4).

    ``None`` signifie « aucune cible » : le workflow route vers ``blocked`` (échec ou
    défense en profondeur — un graphe exécutable garantit l'unicité au chargement,
    D48). La règle ne dépend d'aucun nom d'étape configurée : seuls ``test``
    (branchement à deux issues) et ``delivery`` (verrou humain) portent une sémantique.
    """
    if valide:
        if etape is Position.DELIVERY:
            return None  # ancre humaine D17 — completed géré par le workflow (§7.4)
        return successeur_de_succes(graphe, etape)
    if etape is Position.TEST and Position.CORRECTION in successeurs_effectifs(graphe, etape):
        return Position.CORRECTION  # boucle obligatoire §3.3 — test non concluant
    return None  # échec fonctionnel hors boucle → blocked (§8.4)


def motifs_graphe_inexecutable(
    etapes_activees: Iterable[Position], arcs: Iterable[Arc]
) -> list[str]:
    """Invariants d'un **graphe exécutable** (D48/ADR-048) — liste vide si conforme.

    Contrôle le graphe **effectif** (``construire_graphe_effectif`` — compression des
    étapes désactivées comprise) et non les seuls arcs déclarés :

    - **G1** ancrage ``delivery`` : l'étape reste activée (§7.4/D30 — approbation humaine
      finale obligatoire ; couvre « toutes les étapes désactivées ») ;
    - **G2** ``ready`` possède exactement un successeur effectif (contrôle auparavant
      tardif, à l'élection — §5.1/§6.3) ;
    - **G3** toute étape activée hors ``test`` (branchement §3.3) et ``delivery`` (verrou
      structurel D17) possède exactement un successeur effectif — ni impasse, ni
      ambiguïté sans condition de routage (§3.6) ;
    - **G4** branche ``test`` : le succès mène à ``delivery`` (unique successeur hors
      correction) ; ``correction`` activée ⇔ ``test`` activée, avec ``test → correction``
      et ``correction → test`` effectifs (§3.3) ;
    - **G5** atteignabilité : toute étape activée est atteignable depuis ``ready``.

    Ces invariants sont validés au **chargement de la configuration** (``config.py``,
    doctrine D7) : une configuration non exécutable bloque le démarrage et n'est jamais
    découverte à l'exécution.
    """
    actives = frozenset(etapes_activees)
    motifs: list[str] = []

    # G1 — ancrage delivery (et cas dégénéré : aucune étape activée).
    if not actives:
        motifs.append(
            "aucune étape d'exécution activée — l'ancre « delivery » (§7.4/D30) est obligatoire"
        )
    elif Position.DELIVERY not in actives:
        motifs.append(
            "ancre §7.4/D30 : l'étape « delivery » ne peut pas être désactivée — "
            "approbation humaine finale obligatoire"
        )

    effectif = construire_graphe_effectif(actives, arcs)

    # G2 — ancrage d'entrée : successeur effectif unique de ready.
    cibles_ready = successeurs_effectifs(effectif, Position.READY)
    if len(cibles_ready) != 1:
        motifs.append(
            f"successeur effectif de « ready » non unique ({len(cibles_ready)} trouvé) — "
            "configuration à arbitrer (§3.5)"
        )

    # G3 — successeur unique par étape (hors test et delivery).
    for etape in ETAPES_EXECUTION:
        if etape not in actives or etape in (Position.TEST, Position.DELIVERY):
            continue
        cibles = successeurs_effectifs(effectif, etape)
        if len(cibles) == 0:
            motifs.append(
                f"étape « {etape.value} » : aucun successeur effectif (impasse) — "
                "configuration à arbitrer (§3.5)"
            )
        elif len(cibles) > 1:
            noms = ", ".join(sorted(cible.value for cible in cibles))
            motifs.append(
                f"étape « {etape.value} » : successeurs effectifs multiples ({noms}) — "
                "condition de routage indéfinie (§3.6)"
            )

    # G4 — branche test (boucle de correction §3.3).
    test_actif = Position.TEST in actives
    correction_active = Position.CORRECTION in actives
    if correction_active and not test_actif:
        motifs.append(
            "étape « correction » activée sans « test » — la boucle §3.3 est sans objet"
        )
    if test_actif:
        cibles_test = successeurs_effectifs(effectif, Position.TEST)
        succes = cibles_test - {Position.CORRECTION}
        if len(succes) != 1:
            noms = ", ".join(sorted(cible.value for cible in succes)) or "aucun"
            motifs.append(
                "branche « test » incohérente : successeur de succès non unique "
                f"({noms}) — §3.3"
            )
        if Position.DELIVERY not in succes:
            motifs.append(
                "branche « test » incohérente : le succès doit mener à « delivery » (§3.3)"
            )
        if correction_active:
            if Position.CORRECTION not in cibles_test:
                motifs.append(
                    "branche « test » incohérente : « test → correction » absent alors que "
                    "l'étape « correction » est activée (§3.3)"
                )
            if Position.TEST not in successeurs_effectifs(effectif, Position.CORRECTION):
                motifs.append(
                    "branche « test » incohérente : « correction → test » obligatoire (§3.3)"
                )

    # G5 — atteignabilité depuis ready (parcours du graphe effectif).
    atteignables: set[Position] = {Position.READY}
    a_explorer = [Position.READY]
    while a_explorer:
        courant = a_explorer.pop()
        for suivant in voisins(effectif, courant):
            if suivant not in atteignables:
                atteignables.add(suivant)
                a_explorer.append(suivant)
    for etape in ETAPES_EXECUTION:
        if etape in actives and etape not in atteignables:
            motifs.append(
                f"étape « {etape.value} » activée mais inatteignable depuis « ready » — "
                "configuration incohérente (§3.6)"
            )

    return motifs
