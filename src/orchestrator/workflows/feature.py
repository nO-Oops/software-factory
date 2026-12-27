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
**précède la clôture** (D17/§7.4). Annulation (§4.5/D22) : terminaison normale d'une
Recipe en cours, puis ``MoveFolder(cancelled)`` et clôture — l'arrêt global est levé si
la fonctionnalité était en ``blocked``.
"""

from __future__ import annotations

from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ApplicationError

with workflow.unsafe.imports_passed_through():
    from orchestrator.features.positions import Position
    from orchestrator.workflows.activites import move_folder, run_recipe, validate_step
    from orchestrator.workflows.taches import DonneesLancement

# Rejeu technique (§8.1 — « retry Temporal dans l'étape ») : la borne n'est pas un
# comptateur de tentatives (§8.2 — aucun compteur métier), les erreurs non rejouables
# court-circuitent la politique. Délais courts : le serveur de dev (C1) et la recette
# locale n'ont pas les latences d'une infrastructure de production.
_REESSAI_TECHNIQUE = RetryPolicy(
    initial_interval=timedelta(seconds=1), backoff_coefficient=2.0
)

_TIMEOUT_COURT = timedelta(seconds=60)


@workflow.defn
class FeatureWorkflow:
    """Machine à états durable d'une fonctionnalité — signaux : ``approbation``,
    ``refus``, ``reprise`` (autorisation de débllocage, D21/§8.4), ``annulation``
    (§4.5/D22), ``arret`` (§8.5) et ``desactivation`` (§3.5/D21 — l'étape occupée est
    abandonnée après terminaison normale d'une Recipe en cours)."""

    def __init__(self) -> None:
        self._approbation = False
        self._refus = False
        self._reprise: str | None = None  # intent_id — consumé à l'attente bloquée
        self._annulation = False
        self._arret = False
        self._desactivation: str | None = None  # intent_id

    # -- Signaux (portes humaines et arrêts — attentes durables, §7.1) -----------

    @workflow.signal
    async def approbation(self, payload: dict[str, str] | None = None) -> None:
        self._approbation = True

    @workflow.signal
    async def refus(self, payload: dict[str, str] | None = None) -> None:
        self._refus = True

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
            await self._deplacer(slug, nom, pre_blocage)  # sortie vers la position consignée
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
            if self._annulation:  # §4.5/D22 — depuis toute position sauf completed
                await self._deplacer(slug, nom, Position.CANCELLED)  # lève l'arrêt global (§4.5)
                return "cancelled"

            if self._arret:  # §8.5 — arrêt demandé : rejeu complet de l'étape (interdiction 5)
                self._arret = False
                continue

            resultat = await workflow.execute_activity(
                run_recipe,
                args=[slug, nom, position.value],  # multi-paramètres — forme SDK (§8.1)
                start_to_close_timeout=timedelta(seconds=entree.borne_execution_s),
                retry_policy=_REESSAI_TECHNIQUE,  # rejeu technique dans l'étape (§8.1/§8.3)
            )

            if self._arret:  # §8.5 — terminaison normale de la Recipe en cours, puis rejeu
                self._arret = False
                continue

            if self._desactivation:  # §3.5/D21 — étape désactivée : blocage après la Recipe
                self._desactivation = None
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
            # résultat global) ; attente durable sur signaux, l'annulation interrompt.
            if validation["mode"] in ("humain", "mixte"):
                await workflow.wait_condition(
                    lambda: self._approbation or self._refus or self._annulation
                )
                if self._annulation:  # §4.5 — annulation depuis la porte humaine
                    await self._deplacer(slug, nom, Position.CANCELLED)
                    return "cancelled"

            if self._refus:  # §7.3/§7.4 — refus humain → blocked (ORIGINES_BLOCAGE, D21)
                self._refus = False
                self._approbation = False
                if await self._bloquer_et_attendre(slug, nom, position, "refus humain (§7.4)"):
                    return "cancelled"
                continue

            self._approbation = False  # porte consommée — la suivante repart proprement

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

    async def _deplacer(
        self, slug: str, nom: str, cible: Position, raison: str | None = None
    ) -> None:
        await workflow.execute_activity(
            move_folder,
            args=[slug, nom, cible.value, raison],  # multi-paramètres — forme SDK
            start_to_close_timeout=_TIMEOUT_COURT,
            retry_policy=_REESSAI_TECHNIQUE,  # dossier absent sous exécution : rejeu (§10.2)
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
        await self._deplacer(slug, nom, Position.BLOCKED, raison=raison)
        await workflow.wait_condition(lambda: self._reprise is not None or self._annulation)
        if self._annulation:  # §4.5 — annulation depuis blocked : l'arrêt global est levé
            await self._deplacer(slug, nom, Position.CANCELLED)
            return True
        self._reprise = None  # signal consommé — une nouvelle autorisation sera requise
        await self._deplacer(slug, nom, position_avant)  # sortie vers la position consignée (D21)
        return False
