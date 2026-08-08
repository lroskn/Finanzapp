"""Wörterbuch: Normalisierung, Vorrangregel, Schonung bestätigter Einträge."""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.models.product_alias import ORIGIN_LLM, ORIGIN_MANUAL, ProductAlias
from app.services import aliases


class TestNormalize:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("BADEJUNGE SCH.", "BADEJUNGE SCH"),
            ("badejunge sch.", "BADEJUNGE SCH"),
            ("  BADEJUNGE   SCH.  ", "BADEJUNGE SCH"),
            ("BADEJUNGE\tSCH.", "BADEJUNGE SCH"),
            # Umlaute falten: derselbe Artikel, zwei Schreibweisen vom Drucker.
            ("MÜSLI", "MUESLI"),
            ("MUESLI", "MUESLI"),
            ("Müsli Schokolade", "MUESLI SCHOKOLADE"),
            ("KÄSE", "KAESE"),
            ("BRÖTCHEN", "BROETCHEN"),
            ("WEISSE SOSSE", "WEISSE SOSSE"),
            ("Weiße Soße", "WEISSE SOSSE"),
            # Innen liegende Zeichen gehören zum Namen.
            ("MILCH 1,5%", "MILCH 1,5%"),
            ("COCA-COLA 0.5L", "COCA-COLA 0.5L"),
            # Ränder werden geputzt.
            ("* AKTION *", "AKTION"),
            ("--RABATT--", "RABATT"),
        ],
    )
    def test_normalisiert(self, raw: str, expected: str) -> None:
        assert aliases.normalize(raw) == expected

    def test_zerlegte_umlaute_werden_zusammengezogen(self) -> None:
        """NFKC vor dem Falten: zerlegtes U+Trema muss wie ein fertiges UE enden.

        Ohne die Normalisierung sieht die Fold-Tabelle nur ein blankes U mit
        einem Kombinationszeichen dahinter und liefert MUSLI statt MUESLI --
        ein Eintrag, der nie wieder getroffen wird.
        """
        zerlegt = "MU\u0308SLI"
        zusammengesetzt = "M\u00dcSLI"

        assert zerlegt != zusammengesetzt
        assert aliases.normalize(zerlegt) == aliases.normalize(zusammengesetzt) == "MUESLI"

    @pytest.mark.parametrize("raw", ["", "   ", "...", "* -- *"])
    def test_ohne_verwertbaren_rest_leer(self, raw: str) -> None:
        assert aliases.normalize(raw) == ""


class TestResolve:
    async def test_findet_was_upsert_geschrieben_hat(self, session) -> None:
        await aliases.upsert(session, "BADEJUNGE SCH.", "Käse")

        found = await aliases.resolve(session, "badejunge   sch")

        assert found is not None
        assert found.category == "Käse"
        assert found.raw_name == "BADEJUNGE SCH"
        assert found.merchant is None
        assert found.origin == ORIGIN_MANUAL
        assert found.is_confirmed

    async def test_unbekannt_ist_none(self, session) -> None:
        assert await aliases.resolve(session, "GIBT ES NICHT") is None

    async def test_leere_bezeichnung_ist_none(self, session) -> None:
        assert await aliases.resolve(session, "...") is None

    async def test_haendlerspezifisch_schlaegt_global(self, session) -> None:
        await aliases.upsert(session, "TOM.", "Gemüse")
        await aliases.upsert(session, "TOM.", "Kosmetik", merchant="ROSSMANN")

        bei_rossmann = await aliases.resolve(session, "TOM.", merchant="ROSSMANN")
        bei_rewe = await aliases.resolve(session, "TOM.", merchant="REWE")
        ohne_haendler = await aliases.resolve(session, "TOM.")

        assert bei_rossmann is not None and bei_rossmann.category == "Kosmetik"
        # Kein Eintrag für REWE → der globale greift.
        assert bei_rewe is not None and bei_rewe.category == "Gemüse"
        # Ohne Händlerkontext ist der händlerspezifische unsichtbar.
        assert ohne_haendler is not None and ohne_haendler.category == "Gemüse"

    async def test_fremder_haendler_bleibt_unsichtbar(self, session) -> None:
        await aliases.upsert(session, "TOM.", "Kosmetik", merchant="ROSSMANN")

        assert await aliases.resolve(session, "TOM.", merchant="REWE") is None
        assert await aliases.resolve(session, "TOM.") is None


class TestResolveMany:
    async def test_loest_stapel_auf(self, session) -> None:
        await aliases.upsert(session, "BADEJUNGE SCH.", "Käse")
        await aliases.upsert(session, "MÜSLI", "Cerealien")

        found = await aliases.resolve_many(
            session, ["badejunge sch", "MUESLI", "UNBEKANNT"]
        )

        # Schlüssel ist der normalisierte Name, Unbekanntes fehlt schlicht.
        assert set(found) == {"BADEJUNGE SCH", "MUESLI"}
        assert found["MUESLI"].category == "Cerealien"

    async def test_vorrangregel_gilt_auch_im_stapel(self, session) -> None:
        await aliases.upsert(session, "TOM.", "Gemüse")
        await aliases.upsert(session, "TOM.", "Kosmetik", merchant="ROSSMANN")

        found = await aliases.resolve_many(session, ["TOM."], merchant="ROSSMANN")

        assert found["TOM"].category == "Kosmetik"

    async def test_leere_eingabe_ohne_abfrage(self, session) -> None:
        assert await aliases.resolve_many(session, []) == {}
        assert await aliases.resolve_many(session, ["", "..."]) == {}


class TestUpsert:
    async def test_zweimal_global_bleibt_eine_zeile(self, session) -> None:
        await aliases.upsert(session, "BADEJUNGE SCH.", "Wurst")
        await aliases.upsert(session, "badejunge sch", "Käse")

        count = await session.scalar(select(func.count()).select_from(ProductAlias))
        found = await aliases.resolve(session, "BADEJUNGE SCH.")

        assert count == 1
        assert found is not None and found.category == "Käse"

    async def test_global_und_haendler_koexistieren(self, session) -> None:
        await aliases.upsert(session, "TOM.", "Gemüse")
        await aliases.upsert(session, "TOM.", "Kosmetik", merchant="ROSSMANN")

        count = await session.scalar(select(func.count()).select_from(ProductAlias))
        assert count == 2

    async def test_vorschlag_ueberschreibt_bestaetigten_nicht(self, session) -> None:
        """Der Kern der Schonung: ein LLM-Lauf darf Handarbeit nicht plattmachen."""
        await aliases.upsert(session, "BADEJUNGE SCH.", "Käse")

        returned = await aliases.upsert(
            session, "BADEJUNGE SCH.", "Backwaren", origin=ORIGIN_LLM, confirmed=False
        )

        assert returned.category == "Käse"
        assert returned.origin == ORIGIN_MANUAL
        assert returned.is_confirmed

        found = await aliases.resolve(session, "BADEJUNGE SCH.")
        assert found is not None and found.category == "Käse"

    async def test_vorschlag_ueberschreibt_vorschlag(self, session) -> None:
        await aliases.upsert(session, "MÜSLI", "Backwaren", origin=ORIGIN_LLM, confirmed=False)
        await aliases.upsert(session, "MÜSLI", "Cerealien", origin=ORIGIN_LLM, confirmed=False)

        found = await aliases.resolve(session, "MÜSLI")

        assert found is not None
        assert found.category == "Cerealien"
        assert not found.is_confirmed

    async def test_bestaetigung_ueberschreibt_vorschlag(self, session) -> None:
        await aliases.upsert(session, "MÜSLI", "Backwaren", origin=ORIGIN_LLM, confirmed=False)

        confirmed = await aliases.upsert(session, "MÜSLI", "Cerealien")

        assert confirmed.category == "Cerealien"
        assert confirmed.origin == ORIGIN_MANUAL
        assert confirmed.is_confirmed

    async def test_vorschlag_bleibt_unbestaetigt(self, session) -> None:
        alias = await aliases.upsert(
            session, "MÜSLI", "Cerealien", origin=ORIGIN_LLM, confirmed=False
        )

        assert alias.confirmed_at is None
        assert alias.origin == ORIGIN_LLM

    async def test_schonung_gilt_pro_haendler(self, session) -> None:
        """Ein bestätigter globaler Eintrag blockiert keinen händlerspezifischen Vorschlag."""
        await aliases.upsert(session, "TOM.", "Gemüse")

        vorschlag = await aliases.upsert(
            session, "TOM.", "Kosmetik", merchant="ROSSMANN", origin=ORIGIN_LLM, confirmed=False
        )

        assert vorschlag.category == "Kosmetik"
        assert not vorschlag.is_confirmed

    async def test_unbrauchbare_bezeichnung_wirft(self, session) -> None:
        with pytest.raises(ValueError, match="keinen Schlüssel"):
            await aliases.upsert(session, "...", "Käse")


class TestSuggestMany:
    async def test_findet_trotz_verlesenem_zeichen(self, session) -> None:
        """Der eigentliche Zweck: ein Tesseract-Verleser darf nicht ins Leere laufen."""
        await aliases.upsert(session, "BADEJUNGE SCH.", "Käse")

        found = await aliases.suggest_many(session, ["BADEJUNCE SCH"])

        assert list(found) == ["BADEJUNCE SCH"]
        (vorschlag,) = found["BADEJUNCE SCH"]
        assert vorschlag.alias.category == "Käse"
        assert vorschlag.score > aliases.SIMILARITY_THRESHOLD

    async def test_fremdes_wort_ergibt_nichts(self, session) -> None:
        await aliases.upsert(session, "BADEJUNGE SCH.", "Käse")

        assert await aliases.suggest_many(session, ["ZAHNPASTA"]) == {}

    async def test_kurze_namen_matchen_nicht_unscharf(self, session) -> None:
        """Bei drei Zeichen ist jeder Verleser zu riskant — die Schwelle fängt das ab."""
        await aliases.upsert(session, "TOM.", "Gemüse")

        assert await aliases.suggest_many(session, ["TOW"]) == {}

    async def test_absteigend_nach_aehnlichkeit(self, session) -> None:
        await aliases.upsert(session, "BADEJUNGE SCHNITT", "Käse")
        await aliases.upsert(session, "BADEJUNGE SCHEIBE", "Wurst")

        found = await aliases.suggest_many(session, ["BADEJUNGE SCHNITT"])

        scores = [s.score for s in found["BADEJUNGE SCHNITT"]]
        assert scores == sorted(scores, reverse=True)
        assert found["BADEJUNGE SCHNITT"][0].alias.category == "Käse"

    async def test_limit_greift(self, session) -> None:
        for i in range(4):
            await aliases.upsert(session, f"BADEJUNGE SCH {i}", f"Kategorie {i}")

        found = await aliases.suggest_many(session, ["BADEJUNGE SCH 0"], limit=2)

        assert len(found["BADEJUNGE SCH 0"]) == 2

    async def test_fremder_haendler_bleibt_auch_unscharf_unsichtbar(self, session) -> None:
        await aliases.upsert(session, "BADEJUNGE SCH.", "Käse", merchant="ROSSMANN")

        assert await aliases.suggest_many(session, ["BADEJUNCE SCH"], merchant="REWE") == {}
        assert await aliases.suggest_many(session, ["BADEJUNCE SCH"]) == {}

    async def test_unbestaetigte_vorschlaege_kommen_mit(self, session) -> None:
        await aliases.upsert(
            session, "BADEJUNGE SCH.", "Käse", origin=ORIGIN_LLM, confirmed=False
        )

        found = await aliases.suggest_many(session, ["BADEJUNCE SCH"])

        (vorschlag,) = found["BADEJUNCE SCH"]
        assert not vorschlag.alias.is_confirmed

    async def test_leere_eingabe_ohne_abfrage(self, session) -> None:
        assert await aliases.suggest_many(session, []) == {}
        assert await aliases.suggest_many(session, ["", "..."]) == {}


class TestLookupMany:
    async def test_exakter_treffer_loest_auf(self, session) -> None:
        await aliases.upsert(session, "BADEJUNGE SCH.", "Käse")

        result = await aliases.lookup_many(session, ["badejunge sch"])

        treffer = result["BADEJUNGE SCH"]
        assert treffer.is_resolved
        assert treffer.exact is not None and treffer.exact.category == "Käse"
        # Wer exakt getroffen hat, braucht keine Vorschläge.
        assert treffer.suggestions == ()

    async def test_verleser_wird_zum_vorschlag_nicht_zur_aufloesung(self, session) -> None:
        """Der Kern der Entscheidung: unscharf heißt vorschlagen, nicht setzen."""
        await aliases.upsert(session, "BADEJUNGE SCH.", "Käse")

        treffer = (await aliases.lookup_many(session, ["BADEJUNCE SCH"]))["BADEJUNCE SCH"]

        assert not treffer.is_resolved
        assert treffer.exact is None
        assert len(treffer.suggestions) == 1
        assert treffer.suggestions[0].alias.category == "Käse"

    async def test_unbestaetigter_eintrag_loest_nicht_auf(self, session) -> None:
        """Unbestätigt heißt Vorschlag — auch bei exakt gleicher Schreibweise.

        Der Fall, den die LLM-Klassifizierung erzeugt: ein Eintrag steht mit
        dem richtigen Schlüssel in der Tabelle, aber kein Mensch hat ihn
        abgesegnet. Ohne diese Trennung setzte die Prüfseite die Kategorie und
        zeigte das grüne Häkchen, als wäre sie bestätigt.
        """
        await aliases.upsert(
            session, "BADEJUNGE SCH.", "Käse", origin=ORIGIN_LLM, confirmed=False
        )

        treffer = (await aliases.lookup_many(session, ["BADEJUNGE SCH."]))["BADEJUNGE SCH"]

        assert not treffer.is_resolved
        assert treffer.exact is None
        # Er verschwindet aber nicht: die unscharfe Suche findet ihn mit
        # Ähnlichkeit 1,0 wieder und die Prüfseite bietet ihn zum Klicken an.
        assert len(treffer.suggestions) == 1
        assert treffer.suggestions[0].alias.category == "Käse"
        assert treffer.suggestions[0].alias.confirmed_at is None
        assert treffer.suggestions[0].score == pytest.approx(1.0)

    async def test_bestaetigung_macht_aus_dem_vorschlag_eine_aufloesung(self, session) -> None:
        await aliases.upsert(
            session, "BADEJUNGE SCH.", "Käse", origin=ORIGIN_LLM, confirmed=False
        )
        assert not (await aliases.lookup_many(session, ["BADEJUNGE SCH."]))[
            "BADEJUNGE SCH"
        ].is_resolved

        # Der Klick auf der Prüfseite: derselbe Eintrag, jetzt von Hand bestätigt.
        await aliases.upsert(session, "BADEJUNGE SCH.", "Käse")

        treffer = (await aliases.lookup_many(session, ["BADEJUNGE SCH."]))["BADEJUNGE SCH"]
        assert treffer.is_resolved
        assert treffer.exact is not None and treffer.exact.category == "Käse"

    async def test_unbekanntes_bleibt_leer(self, session) -> None:
        treffer = (await aliases.lookup_many(session, ["ZAHNPASTA"]))["ZAHNPASTA"]

        assert not treffer.is_resolved
        assert treffer.suggestions == ()

    async def test_ganzer_beleg_gemischt(self, session) -> None:
        await aliases.upsert(session, "BADEJUNGE SCH.", "Käse")
        await aliases.upsert(session, "MÜSLI", "Cerealien")

        result = await aliases.lookup_many(
            session, ["MUESLI", "BADEJUNCE SCH", "ZAHNPASTA"]
        )

        assert set(result) == {"MUESLI", "BADEJUNCE SCH", "ZAHNPASTA"}
        assert result["MUESLI"].is_resolved
        assert not result["BADEJUNCE SCH"].is_resolved
        assert result["BADEJUNCE SCH"].suggestions
        assert not result["ZAHNPASTA"].is_resolved
        assert result["ZAHNPASTA"].suggestions == ()

    async def test_haendlerspezifisch_schlaegt_global_auch_hier(self, session) -> None:
        await aliases.upsert(session, "TOM.", "Gemüse")
        await aliases.upsert(session, "TOM.", "Kosmetik", merchant="ROSSMANN")

        result = await aliases.lookup_many(session, ["TOM."], merchant="ROSSMANN")

        assert result["TOM"].exact is not None
        assert result["TOM"].exact.category == "Kosmetik"

    async def test_leere_eingabe(self, session) -> None:
        assert await aliases.lookup_many(session, []) == {}
        assert await aliases.lookup_many(session, ["..."]) == {}


class TestKnownCategories:
    """Das Vokabular, das die datalist füllt und das LLM-enum begrenzt."""

    async def test_leer_ohne_eintraege(self, session) -> None:
        assert await aliases.known_categories(session) == []

    async def test_alphabetisch_und_entdoppelt(self, session) -> None:
        await aliases.upsert(session, "GOUDA", "Käse")
        await aliases.upsert(session, "BRIE", "Käse")
        await aliases.upsert(session, "APFEL", "Obst")

        assert await aliases.known_categories(session) == ["Käse", "Obst"]

    async def test_unbestaetigte_zaehlen_nicht_mit(self, session) -> None:
        """Sonst setzt sich das Modell sein eigenes Vokabular.

        Ein LLM-Vorschlag legt eine Kategorie an, die niemand abgesegnet hat.
        Zählte sie mit, wäre das Modell beim nächsten Durchlauf auf seine
        eigenen Erfindungen festgenagelt — auch auf die falschen.
        """
        await aliases.upsert(session, "GOUDA", "Käse")
        await aliases.upsert(
            session, "HIMBEERE", "Marmelade", origin=ORIGIN_LLM, confirmed=False
        )

        assert await aliases.known_categories(session) == ["Käse"]

    async def test_bestaetigen_nimmt_die_kategorie_auf(self, session) -> None:
        """Der Klick auf der Prüfseite ist, was eine Kategorie amtlich macht."""
        await aliases.upsert(
            session, "HIMBEERE", "Joghurt", origin=ORIGIN_LLM, confirmed=False
        )
        assert await aliases.known_categories(session) == []

        await aliases.upsert(session, "HIMBEERE", "Joghurt")

        assert await aliases.known_categories(session) == ["Joghurt"]
