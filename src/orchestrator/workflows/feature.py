"""``FeatureWorkflow`` — un workflow par fonctionnalité (D39 pt 1 / conception §7.2).

Ouvert à la première élection (``ready → analysis``, gel des exigences D41 porté par
l'activité ``MoveFolder``), clôturé lorsque la fonctionnalité atteint ``completed`` ou
``cancelled``. Entre-temps le workflow se **passe sur des signaux** aux portes humaines
(approbation, refus), à l'autorisation de reprise (débllocage §8.4/D21) et à l'arrêt
(§8.5), ainsi qu'en ``blocked`` — attente durable native de Temporal, sans minuterie
métier (seule l'attente d'une Recipe est bornée, §8.5 — borne épinglée au lancement).

Déroulé nominal (§7.2) : ``MoveFolder(étape) → RunRecipe(recipe épinglée) →
ValidateStep(modes §7.2)`` ; validation OK → arc suivant (graphe effectif rechargé à
chaque borne, §3.5/D20) ; ``test`` non concluant → correction puis retour obligatoire en
``test`` (§3.3, boucle sans borne) ; échec fonctionnel ou refus humain → ``blocked`` +
attente durable — §7.2 : un échec de contrôle automatique est un échec fonctionnel, le
routage (§3.3/§8.4) précède les portes humaines qui ne s'ouvrent que sur résultat
valide (« mixte : contrôles automatiques **précèdent** l'approbation humaine ») ;
erreur technique → rejeu Temporal dans l'étape (interdiction 5).
``delivery`` approvisionné → signal d'approbation humaine → ``MoveFolder(completed)``
**précède la clôture** (D17/§7.4). Annulation (§4.5/D22, P1-10/D59) : la Recipe en
cours va à son terme, puis l'annulation est traitée **dès la fin normale de la
Recipe** — avant validation, routage, porte ouverte et tout mouvement intermédiaire — ;
``MoveFolder(cancelled)`` et clôture, l'arrêt global est levé si la fonctionnalité
était en ``blocked``. Décisions humaines (§7.3, P1-09/D58) : ``approbation`` et
``refus`` portent un ``decision_id`` — un signal rejoué avec le même identifiant
(réconciliation d'une commande durable) est ignoré silencieusement ; toute décision
orphane (D52) reste consignée rejetée. Arrêt (§8.5/D53) : annulation de l'activité
``run_recipe`` en cours (heartbeat — escalade réelle du groupe de processus et
terminaison confirmée), puis rejeu unique de l'étape. Reprise (§8.4/D21/D55) : la
sortie de ``blocked`` n'est admise que si l'étape pré-blocage est active dans la
configuration effective, vérifiée par la primitive de mouvement juste avant le rename ;
sinon le dossier demeure en ``blocked``, le motif est consigné (« Refus et motifs ») et
l'attente d'une nouvelle autorisation reprend. Désactivation (§3.5/D21, P0-04/D56) : le
signal est une notification de changement, pas une décision irréversible — la
configuration effective est relue à la fin de la Recipe (instantané ``etapes_activees``
du résultat, seule la dernière configuration compte) : étape réactivée → intention
périmée ignorée (trace « intention périmée »), poursuite selon le graphe courant ;
étape toujours désactivée → ``blocked`` après la Recipe (D21).
"""

from __future__ import annotations

import contextlib
from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError

with workflow.unsafe.imports_passed_through():
    from orchestrator.features.positions import Position
    from orchestrator.journal.evenements import CategorieJournal
    from orchestrator.workflows.activites import (
        TYPE_ERREUR_REPRISE_ETAPE_DESACTIVEE,
        journal_write,
        move_folder,
        run_recipe,
        validate_step,
    )
    from orchestrator.workflows.taches import DonneesLancement, PorteHumaine

# Rejeu technique (§8.1 — « retry Temporal dans l'étape ») : la borne n'est pas un
# comptateur de tentatives (§8.2 — aucun compteur métier), les erreurs non rejouables
# court-circuitent la politique. Délais courts : le serveur de dev (C1) et la recette
# locale n'ont pas les latences d'une infrastructure de production.
_REESSAI_TECHNIQUE = RetryPolicy(
    initial_interval=timedelta(seconds=1), backoff_coefficient=2.0
)

_TIMEOUT_COURT = timedelta(seconds=60)

#: Heartbeat de l'activité ``run_recipe`` (D53/ADR-053) — canal d'arrêt §8.5 : Temporal
#: ne délivre la demande d'annulation d'une activité en cours qu'en réponse à ses
#: heartbeats ; l'activité bat toutes les 0,5 s (``activites.INTERVALLE_HEARTBEAT_S``).
_HEARTBEAT_RECIPE = timedelta(seconds=10)


@workflow.defn
class FeatureWorkflow:
    """Machine à états durable d'une fonctionnalité — signaux : ``approbation``,
    ``refus``, ``reprise`` (autorisation de débllocage, D21/§8.4), ``annulation``
    (§4.5/D22), ``arret`` (§8.5) et ``desactivation`` (§3.5/D21 — l'étape occupée est
    abandonnée après terminaison normale d'une Recipe en cours)."""

    def __init__(self) -> None:
        self._porte: PorteHumaine | None = None  # porte humaine ouverte (D52/ADR-052)
        self._decisions: list[dict[str, str]] = []  # signaux de porte reçus — jamais appliqués
        #: P1-09/D58 — identifiants de décision déjà reçus : un rejeu de livraison
        #: (réconciliation d'une commande durable) est ignoré silencieusement.
        self._decisions_vues: set[str] = set()
        self._reprise: str | None = None  # intent_id — consumé à l'attente bloquée
        self._annulation = False
        self._arret = False
        self._desactivation: str | None = None  # intent_id

    # -- Signaux (portes humaines et arrêts — attentes durables, §7.1) -----------

    @workflow.signal
    async def approbation(self, payload: dict[str, str] | None = None) -> None:
        # D52/ADR-052 — une décision est rattachée à une porte par son gate_id ; elle
        # n'est jamais appliquée au seul motif qu'un signal est arrivé. D58/P1-09 — un
        # signal rejoué avec le même decision_id (réconciliation) est ignoré.
        donnees = payload or {}
        if not self._decision_nouvelle(donnees):
            return
        self._decisions.append(
            {
                "decision": "approbation",
                "gate_id": donnees.get("gate_id", ""),
                "decision_id": donnees.get("decision_id", ""),
            }
        )

    @workflow.signal
    async def refus(self, payload: dict[str, str] | None = None) -> None:
        donnees = payload or {}
        if not self._decision_nouvelle(donnees):
            return
        self._decisions.append(
            {
                "decision": "refus",
                "gate_id": donnees.get("gate_id", ""),
                "motif": donnees.get("motif", ""),
                "decision_id": donnees.get("decision_id", ""),
            }
        )

    def _decision_nouvelle(self, donnees: dict[str, str]) -> bool:
        """P1-09/D58 — idempotence de la livraison : un ``decision_id`` déjà reçu n'est
        jamais traité une seconde fois (le rejeu de réconciliation est silencieux)."""
        decision_id = donnees.get("decision_id", "")
        if not decision_id:
            return True  # signal sans identifiant (tests, historique) — traité tel quel
        if decision_id in self._decisions_vues:
            return False
        self._decisions_vues.add(decision_id)
        return True

    @workflow.signal
    async def reprise(self, payload: dict[str, str] | None = None) -> None:
        self._reprise = (payload or {}).get("intent_id") or "sans-intent"

    @workflow.signal
    async def annulation(self, payload: dict[str, str] | None = None) -> None:
        self._annulation = True

    @workflow.signal
    async def arret(self, payload: dict[str, str] | None = None) -> None:
        self._arret = True

    @workflow.signal
    async def desactivation(self, payload: dict[str, str] | None = None) -> None:
        self._desactivation = (payload or {}).get("intent_id") or "sans-intent"

    # -- Porte humaine : interrogation, rejets (D52/ADR-052) -----------------------

    @workflow.query
    def porte_humaine(self) -> dict[str, str] | None:
        """Porte humaine actuellement ouverte (query Temporal) — ``None`` hors attente.

        L'interface n'affiche approbation/refus que si cette porte est ouverte et
        transmet son ``id`` en ``gate_id`` du signal."""
        return self._porte.model_dump(mode="json") if self._porte is not None else None

    def _decision_porte(self) -> dict[str, str] | None:
        if self._porte is None:
            return None
        for decision in self._decisions:
            if decision.get("gate_id") == self._porte.id:
                return decision
        return None

    def _decisions_hors_porte(self) -> list[dict[str, str]]:
        """Extrait les décisions qui ne visent pas la porte ouverte (ou aucune porte)."""
        if self._porte is None:
            rejets = list(self._decisions)
            self._decisions.clear()
            return rejets
        rejets = [d for d in self._decisions if d.get("gate_id") != self._porte.id]
        self._decisions = [d for d in self._decisions if d.get("gate_id") == self._porte.id]
        return rejets

    async def _consigner_rejets(
        self, slug: str, nom: str, rejets: list[dict[str, str]]
    ) -> None:
        """Décisions orphelines — sans effet, consignées rejetées (D24/D52, §12)."""
        for rejet in rejets:
            donnees: dict[str, Any] = {
                "decision": f"{rejet.get('decision', 'decision')}_rejetee",
                "motif": "porte absente ou obsolète (D52)",
                "gate_id": rejet.get("gate_id", ""),
                "etape_courante": self._porte.etape if self._porte is not None else "",
                "porte_courante": self._porte.id if self._porte is not None else "",
            }
            if rejet.get("motif"):
                donnees["motif_refus"] = rejet["motif"]
            if rejet.get("decision_id"):
                donnees["decision_id"] = rejet["decision_id"]
            await workflow.execute_activity(
                journal_write,
                args=[slug, CategorieJournal.DECISIONS_HUMAINES.value, nom, donnees],
                start_to_close_timeout=_TIMEOUT_COURT,
                retry_policy=_REESSAI_TECHNIQUE,
            )

    # -- Déroulé -----------------------------------------------------------------

    @workflow.run
    async def run(self, entree: DonneesLancement) -> str:
        slug = entree.slug
        nom = entree.fonctionnalite

        # -- Phase 1 — ouverture (§7.2 : l'élection porte ready → première étape ;
        # le redémarrage après autorisation humaine sort vers la position consignée).
        if entree.position_initiale is Position.BLOCKED:  # redémarrage §8.4 (D21)
            pre_blocage = entree.pre_blocage
            if pre_blocage is None:  # défense en profondeur — contrat d'entrée validé
                raise ApplicationError(
                    "redémarrage depuis blocked sans position pré-blocage (D21)",
                    non_retryable=True,
                )
            # D55/ADR-055 — sortie vers la position consignée uniquement si l'étape y
            # est active dans la configuration effective (revérifiée par la primitive
            # de mouvement) ; sinon le dossier reste en blocked et l'attente reprend.
            if (
                not await self._tenter_reprise(slug, nom, pre_blocage)
                and await self._attendre_reprise(slug, nom, pre_blocage)
            ):
                return "cancelled"
            position = pre_blocage  # rejeu complet de l'étape (§8.3 — aucune reprise à mi-parcours)
        else:  # élection (§6.3 — successeur de ready au moment de la consommation)
            prochaine = entree.prochaine_etape
            if prochaine is None:  # défense en profondeur — contrat d'entrée validé
                raise ApplicationError(
                    "élection sans prochaine étape (§6.3)", non_retryable=True
                )
            await self._deplacer(slug, nom, prochaine)  # ready → X (gel D41 si analysis)
            position = prochaine

        # -- Phase 2 — boucle d'étapes (§7.2).
        while True:
            if await self._annuler_si_demande(slug, nom):
                return "cancelled"

            if self._arret:  # §8.5 — arrêt demandé : rejeu complet de l'étape (interdiction 5)
                self._arret = False
                continue

            # D52/ADR-052 — décisions reçues hors porte (pendant une Recipe, un blocage
            # ou une étape automatique) : sans effet, consignées rejetées.
            await self._consigner_rejets(slug, nom, self._decisions_hors_porte())

            # D53/ADR-053 — l'activité est lancée sans être attendue en ligne : le
            # signal d'arrêt §8.5 peut l'annuler en cours d'exécution (heartbeat).
            tache_recipe = workflow.start_activity(
                run_recipe,
                args=[slug, nom, position.value],  # multi-paramètres — forme SDK (§8.1)
                start_to_close_timeout=timedelta(seconds=entree.borne_execution_s),
                heartbeat_timeout=_HEARTBEAT_RECIPE,
                retry_policy=_REESSAI_TECHNIQUE,  # rejeu technique dans l'étape (§8.1/§8.3)
                cancellation_type=(
                    workflow.ActivityCancellationType.WAIT_CANCELLATION_COMPLETED
                ),
            )
            def _recipe_terminee_ou_arret(tache: Any = tache_recipe) -> bool:
                # Défaut lié à l'itération courante (pas de capture de boucle).
                return bool(tache.done()) or self._arret

            await workflow.wait_condition(_recipe_terminee_ou_arret)
            if self._arret and not tache_recipe.done():
                # §8.5/D53 — arrêt effectif : annulation de l'activité (escalade réelle
                # sur le groupe de processus) ; la confirmation (WAIT_CANCELLATION_
                # COMPLETED : processus terminé et consigné) est attendue avant le rejeu.
                self._arret = False  # signal consommé — un seul rejeu, jamais en boucle
                tache_recipe.cancel()
                with contextlib.suppress(BaseException):  # confirmation ou fin en erreur
                    await tache_recipe
                continue

            resultat = await tache_recipe
            if self._arret:  # signal arrivé avec la fin de la Recipe — consommé, rejeu
                self._arret = False
                continue

            # P1-10/D59 — §4.5/D22 : l'annulation reçue pendant la Recipe est traitée dès
            # la fin normale de celle-ci (processus Goose terminé), avant toute validation,
            # toute désactivation ou tout mouvement intermédiaire.
            if await self._annuler_si_demande(slug, nom):
                return "cancelled"

            if self._desactivation:
                # P0-04/D56 — §3.5/D21 : le signal est une notification de changement,
                # pas une décision irréversible. La configuration effective est relue à
                # la fin de la Recipe (instantané du résultat, seule la dernière
                # modification compte) : étape réactivée → intention périmée ignorée et
                # poursuite selon le graphe courant ; étape toujours désactivée →
                # blocage D21 après terminaison normale de la Recipe.
                self._desactivation = None
                etapes_activees = resultat.get("etapes_activees")
                if etapes_activees is not None and position.value in etapes_activees:
                    await self._consigner_desactivation_perimee(slug, nom, position)
                else:
                    if await self._bloquer_et_attendre(
                        slug, nom, position, "étape désactivée (§3.5/D21)"
                    ):
                        return "cancelled"
                    continue  # rejeu complet de l'étape rejouée (§8.3)

            validation = await workflow.execute_activity(
                validate_step,
                # D50/ADR-050 — contexte épinglé au lancement transmis tel quel ;
                # un contexte absent est refusé par l'activité (application non rejouable).
                args=[
                    slug,
                    nom,
                    position.value,
                    bool(resultat["succes"]),
                    resultat.get("contexte"),
                ],
                start_to_close_timeout=_TIMEOUT_COURT,
                retry_policy=RetryPolicy(
                    initial_interval=timedelta(seconds=1), maximum_attempts=5
                ),
            )

            # P1-10/D59 — annulation reçue pendant la validation : traitée avant tout
            # routage (aucun mouvement intermédiaire vers l'étape suivante ou correction,
            # aucune porte ouverte). §4.5/D22.
            if await self._annuler_si_demande(slug, nom):
                return "cancelled"

            # §7.2 — « un échec de contrôle automatique est un échec fonctionnel » : le
            # routage précède les portes humaines (« mixte : contrôles automatiques
            # **précèdent** l'approbation humaine »). En test, une suite rouge passe en
            # correction sans porte (§3.3) ; hors test (§8.4), blocked + attente
            # durable — aucun chemin neuf n'est créé, aucune reprise automatique.
            if not validation["deterministe_valide"]:
                prochaine = validation.get("prochaine_etape")
                if prochaine:  # test non concluant → correction (§3.3, retour obligatoire)
                    await self._deplacer(slug, nom, Position(prochaine))
                    position = Position(prochaine)
                    continue
                # Échec fonctionnel hors test (§8.4) → blocked + attente durable.
                if await self._bloquer_et_attendre(
                    slug, nom, position, f"échec fonctionnel en « {position.value} » (§8.4)"
                ):
                    return "cancelled"
                continue

            # Portes humaines (matrice §7.2 — l'ancre de delivery est humaine, D30) :
            # sur résultat valide uniquement (§7.2/§7.3 — l'appréciation porte sur le
            # résultat global). D52/ADR-052 — la porte est identifiée par étape#run_id ;
            # seules les décisions portant son gate_id sont consommées, les autres sont
            # rejetées et consignées.
            if validation["mode"] in ("humain", "mixte"):
                self._porte = PorteHumaine(
                    id=f"{position.value}#{resultat['run_id']}",
                    etape=position.value,
                    run_id=str(resultat["run_id"]),
                    mode=validation["mode"],
                )
                await self._consigner_rejets(slug, nom, self._decisions_hors_porte())
                while self._decision_porte() is None and not self._annulation:
                    await workflow.wait_condition(
                        lambda: self._annulation or bool(self._decisions)
                    )
                    if self._annulation:
                        break
                    if self._decision_porte() is None:
                        await self._consigner_rejets(
                            slug, nom, self._decisions_hors_porte()
                        )
                if self._annulation:  # §4.5 — annulation depuis la porte humaine
                    self._porte = None
                    self._decisions.clear()
                    await self._deplacer(slug, nom, Position.CANCELLED)
                    return "cancelled"
                decision = self._decision_porte()
                if decision is None:  # défense — la boucle ne sort que sur décision/annulation
                    raise ApplicationError(
                        "attente de porte humaine terminée sans décision (D52)",
                        non_retryable=True,
                    )
                self._decisions.remove(decision)
                self._porte = None
                # Doublons de la même porte / décisions orphelines arrivés pendant
                # l'attente : rejetés et consignés (jamais reportés sur la porte suivante).
                await self._consigner_rejets(slug, nom, list(self._decisions))
                self._decisions.clear()
                if decision["decision"] == "refus":  # §7.3/§7.4 — refus humain → blocked (D21)
                    if await self._bloquer_et_attendre(
                        slug, nom, position, "refus humain (§7.4)"
                    ):
                        return "cancelled"
                    continue

            if position is Position.DELIVERY:  # D17/§7.4 — le mouvement précède la clôture
                await self._deplacer(slug, nom, Position.COMPLETED)  # ancre humaine (D30)
                return "completed"

            prochaine = validation.get("prochaine_etape")
            if not prochaine:
                # Défense en profondeur — le graphe est validé au chargement (D48/ADR-048) ;
                # aucun échec non rejouable ne laisse la fonctionnalité immobilisée dans une
                # étape active : routage §8.4 (blocked + attente durable, arbitrage humain).
                if await self._bloquer_et_attendre(
                    slug,
                    nom,
                    position,
                    "graphe sans successeur effectif — configuration à arbitrer (§3.5)",
                ):
                    return "cancelled"
                continue
            # Graphe rechargé à la borne d'étape (§3.5/D20).
            await self._deplacer(slug, nom, Position(prochaine))
            position = Position(prochaine)

    # -- Helpers -------------------------------------------------------------------

    async def _annuler_si_demande(self, slug: str, nom: str) -> bool:
        """§4.5/D22, P1-10/D59 — l'annulation est traitée dès qu'elle est constatée
        sans processus Goose en cours (fin de Recipe, fin de validation, tour de boucle) :
        mouvement direct vers ``cancelled`` (lève l'arrêt global §4.5), sans étape
        intermédiaire. Retourne ``True`` si l'annulation a été appliquée."""
        if not self._annulation:
            return False
        await self._deplacer(slug, nom, Position.CANCELLED)
        return True

    async def _deplacer(
        self, slug: str, nom: str, cible: Position, raison: str | None = None
    ) -> None:
        await workflow.execute_activity(
            move_folder,
            args=[slug, nom, cible.value, raison],  # multi-paramètres — forme SDK
            start_to_close_timeout=_TIMEOUT_COURT,
            retry_policy=_REESSAI_TECHNIQUE,  # dossier absent sous exécution : rejeu (§10.2)
        )

    async def _consigner_desactivation_perimee(
        self, slug: str, nom: str, position: Position
    ) -> None:
        """§6.3, P0-04/D56 — intention de désactivation périmée : l'étape occupée a
        été réactivée pendant la Recipe (seule la dernière configuration effective
        compte, §3.5/D20). Simple trace technique « intention périmée » dans une
        catégorie existante (D31) — aucune catégorie neuve ; la fonctionnalité poursuit
        selon le graphe courant."""
        await workflow.execute_activity(
            journal_write,
            args=[
                slug,
                CategorieJournal.ERREURS_TECHNIQUES_FONCTIONNELLES.value,
                nom,
                {
                    "nature": "intention périmée",
                    "motif": (
                        f"étape « {position.value} » réactivée pendant la Recipe — "
                        "désactivation ignorée (§3.5/D20)"
                    ),
                    "etape": position.value,
                },
            ],
            start_to_close_timeout=_TIMEOUT_COURT,
            retry_policy=_REESSAI_TECHNIQUE,
        )

    async def _bloquer_et_attendre(
        self, slug: str, nom: str, position_avant: Position, raison: str
    ) -> bool:
        """§8.4/D21 — mouvement vers ``blocked`` puis attente durable sous autorisation
        humaine explicite (§3.6). Retourne ``True`` si l'annulation a interrompu (§4.5).

        La péremption des signaux de reprise **précède le mouvement** : tout signal
        antérieur au blocage est périmé (D21), tandis qu'un signal postérieur — seul
        possible une fois le dossier en ``blocked`` (l'autorisation de reprise n'est
        émise que depuis cette position, §8.4) — ne peut plus être avalé par la
        fenêtre d'entrée dans l'attente durable."""
        self._reprise = None  # signaux antérieurs au blocage périmés (D21)
        self._porte = None  # aucune porte ouverte en blocked (D52)
        await self._deplacer(slug, nom, Position.BLOCKED, raison=raison)
        # Décisions de porte reçues pendant le mouvement : sans effet, consignées rejetées.
        await self._consigner_rejets(slug, nom, self._decisions_hors_porte())
        return await self._attendre_reprise(slug, nom, position_avant)

    async def _tenter_reprise(
        self, slug: str, nom: str, position_avant: Position
    ) -> bool:
        """Sortie de ``blocked`` vers ``position_avant`` (D21/D55/ADR-055).

        La primitive de mouvement revérifie la configuration effective juste avant le
        rename : si l'étape pré-blocage est désactivée, aucun déplacement n'a lieu —
        le motif clair est consigné (« Refus et motifs », D24) et ``False`` est
        retourné (le dossier reste en ``blocked``, l'attente continue). Une annulation
        déjà demandée interrompt la reprise avant tout mouvement (P1-10/D59) : le
        dossier partira en ``cancelled`` depuis ``blocked``."""
        if self._annulation:
            return False
        try:
            await self._deplacer(slug, nom, position_avant)
            return True
        except ApplicationError as exc:
            if exc.type != TYPE_ERREUR_REPRISE_ETAPE_DESACTIVEE:
                raise
            await workflow.execute_activity(
                journal_write,
                args=[
                    slug,
                    CategorieJournal.REFUS_ET_MOTIFS.value,
                    nom,
                    {
                        "nature": "reprise_refusee",
                        "motif": exc.message,
                        "etape_pre_blocage": position_avant.value,
                    },
                ],
                start_to_close_timeout=_TIMEOUT_COURT,
                retry_policy=_REESSAI_TECHNIQUE,
            )
            return False

    async def _attendre_reprise(
        self, slug: str, nom: str, position_avant: Position
    ) -> bool:
        """Attente durable en ``blocked`` (§8.4/D21) jusqu'à une reprise effective.

        Chaque autorisation reçue est consommée puis soumise à ``_tenter_reprise`` —
        une étape pré-blocage désactivée laisse le dossier en ``blocked`` (D55/ADR-055).
        Retourne ``True`` si l'annulation a interrompu (§4.5)."""
        while True:
            await workflow.wait_condition(lambda: self._reprise is not None or self._annulation)
            if self._annulation:  # §4.5 — annulation depuis blocked : l'arrêt global est levé
                await self._deplacer(slug, nom, Position.CANCELLED)
                return True
            self._reprise = None  # signal consommé — une nouvelle autorisation sera requise
            if await self._tenter_reprise(slug, nom, position_avant):
                return False
