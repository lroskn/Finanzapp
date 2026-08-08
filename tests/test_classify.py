"""LLM-Klassifizierung: Vorschläge schreiben, ohne je etwas zu überschreiben.

Kein Test hier spricht mit einer echten API. ``conftest.py`` leert
``ANTHROPIC_API_KEY``; wo ein Klassifizierer gebraucht wird, steht ein Doppel
im Test. Ein Testlauf, der Geld kostet, wäre ein Konstruktionsfehler.
"""

from __future__ import annotations

from collections.abc import Sequence
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.llm.base import Classification, Classifier, ClassifierError, NoopClassifier
from app.llm.claude import (
    MIN_VOCABULARY,
    ClaudeClassifier,
    _schema,
    _user_message,
)
from app.models.product_alias import ORIGIN_LLM, ORIGIN_MANUAL, ProductAlias
from app.services import aliases as alias_service
from app.services import classify as service
from tests.conftest import AUTH


class StubClassifier:
    """Antwortet aus einer festen Tabelle und merkt sich, was gefragt wurde."""

    name = "stub"

    def __init__(self, answers: dict[str, str | None]) -> None:
        self.answers = answers
        self.seen_names: list[str] = []
        self.seen_categories: list[str] = []
        self.seen_merchant: str | None = None
        self.calls = 0

    async def classify(
        self,
        names: Sequence[str],
        *,
        categories: Sequence[str],
        merchant: str | None = None,
    ) -> list[Classification]:
        self.calls += 1
        self.seen_names = list(names)
        self.seen_categories = list(categories)
        self.seen_merchant = merchant
        return [Classification(raw_name=n, category=self.answers.get(n)) for n in names]


def test_stub_erfuellt_den_vertrag() -> None:
    """Wenn der Doppel vom Protokoll abweicht, testet der Rest nichts."""
    assert isinstance(StubClassifier({}), Classifier)
    assert isinstance(NoopClassifier(), Classifier)


# ---------------------------------------------------------------------------
# Der Dienst
# ---------------------------------------------------------------------------


class TestClassifyUnknown:
    async def test_schreibt_unbestaetigte_vorschlaege(self, session) -> None:
        stub = StubClassifier({"BADEJUNGE SCH": "Käse"})

        report = await service.classify_unknown(
            session, ["BADEJUNGE SCH."], classifier=stub
        )

        assert (report.requested, report.classified, report.undecided) == (1, 1, 0)
        (alias,) = report.written
        assert alias.category == "Käse"
        assert alias.origin == ORIGIN_LLM
        # Das Entscheidende: kein Mensch hat das abgesegnet.
        assert alias.confirmed_at is None

    async def test_vorschlag_loest_nicht_auf(self, session) -> None:
        """Der Grund, warum das Ganze ungefährlich ist.

        Ein LLM-Vorschlag darf die Kategorie nicht setzen — sonst stünde er auf
        der Prüfseite mit dem grünen Häkchen, als wäre er bestätigt.
        """
        stub = StubClassifier({"BADEJUNGE SCH": "Käse"})
        await service.classify_unknown(session, ["BADEJUNGE SCH."], classifier=stub)

        treffer = (await alias_service.lookup_many(session, ["BADEJUNGE SCH."]))[
            "BADEJUNGE SCH"
        ]

        assert not treffer.is_resolved
        assert treffer.exact is None
        assert [s.alias.category for s in treffer.suggestions] == ["Käse"]

    async def test_bestaetigtes_wird_nie_angefasst(self, session) -> None:
        """Die Schonung aus upsert(), hier als Ende-zu-Ende-Zusage."""
        await alias_service.upsert(session, "BADEJUNGE SCH.", "Käse")
        stub = StubClassifier({"BADEJUNGE SCH": "Süßwaren"})

        report = await service.classify_unknown(
            session, ["BADEJUNGE SCH."], classifier=stub
        )

        assert (report.skipped, report.classified) == (1, 0)
        # Gar nicht erst gefragt — das spart auch die Token.
        assert stub.calls == 0
        alias = await alias_service.resolve(session, "BADEJUNGE SCH.")
        assert alias.category == "Käse"
        assert alias.origin == ORIGIN_MANUAL

    async def test_bereits_vorgeschlagenes_wird_uebersprungen(self, session) -> None:
        """Ein zweiter Durchlauf über dieselben Belege kostet nichts.

        Auch ein *abgelehnter* Vorschlag wird damit nicht stur neu erzeugt.
        """
        stub = StubClassifier({"MUESLI": "Cerealien"})
        await service.classify_unknown(session, ["MÜSLI"], classifier=stub)

        report = await service.classify_unknown(session, ["MÜSLI"], classifier=stub)

        assert (report.skipped, report.classified) == (1, 0)
        assert stub.calls == 1  # der erste Durchlauf, nicht der zweite

    async def test_unentschieden_schreibt_nichts(self, session) -> None:
        """null ist eine gültige Antwort, kein Fehler."""
        stub = StubClassifier({"XYZ QRS": None})

        report = await service.classify_unknown(session, ["XYZ QRS"], classifier=stub)

        assert (report.classified, report.undecided) == (0, 1)
        assert await session.scalar(select(ProductAlias).limit(1)) is None

    async def test_zuordnung_ueber_den_namen_nicht_die_position(self, session) -> None:
        """Ein Modell, das eine Zeile verschluckt, darf nicht alles verschieben.

        Ohne Zuordnung über den Namen bekäme hier BROT die Kategorie von KAESE.
        """

        class ReorderingStub(StubClassifier):
            async def classify(self, names, *, categories, merchant=None):
                self.calls += 1
                # Erste Zeile fehlt, Rest in umgekehrter Reihenfolge.
                return [
                    Classification(raw_name="BROT", category="Backwaren"),
                    Classification(raw_name="KAESE", category="Käse"),
                ]

        report = await service.classify_unknown(
            session, ["MILCH", "KAESE", "BROT"], classifier=ReorderingStub({})
        )

        assert report.classified == 2
        geschrieben = {a.raw_name: a.category for a in report.written}
        assert geschrieben == {"KAESE": "Käse", "BROT": "Backwaren"}
        assert report.undecided == 1  # MILCH kam nicht zurück

    async def test_bekannte_kategorien_gehen_als_vokabular_mit(self, session) -> None:
        await alias_service.upsert(session, "GOUDA", "Käse")
        await alias_service.upsert(session, "APFEL", "Obst")
        stub = StubClassifier({})

        await service.classify_unknown(session, ["BADEJUNGE SCH."], classifier=stub)

        assert stub.seen_categories == ["Käse", "Obst"]

    async def test_haendler_ist_hinweis_aber_der_eintrag_wird_global(self, session) -> None:
        """Der Händler geht ans Modell, nicht in die Zeile.

        Ein Eintrag gilt erst mal überall und wird nur bei einer echten
        Kollision händlerspezifisch — dieselbe Regel, nach der die Prüfseite
        bestätigte Einträge anlegt. Sonst entstünde bei jedem Klick auf einen
        Vorschlag eine Karteileiche: das LLM schreibt (ROSSMANN, TOM), der
        Mensch bestätigt das globale (NULL, TOM), und die erste Zeile bliebe
        unbestätigt für immer stehen.
        """
        stub = StubClassifier({"TOM": "Kosmetik"})

        await service.classify_unknown(
            session, ["TOM."], merchant="ROSSMANN", classifier=stub
        )

        assert stub.seen_merchant == "ROSSMANN"
        alias = await alias_service.resolve(session, "TOM.")
        assert alias is not None
        assert alias.merchant is None
        assert alias.category == "Kosmetik"

    async def test_haendlerspezifischer_eintrag_zaehlt_als_bekannt(self, session) -> None:
        """Wo ein Mensch schon eine Kollision aufgelöst hat, wird nicht gefragt."""
        await alias_service.upsert(session, "TOM.", "Kosmetik", merchant="ROSSMANN")
        stub = StubClassifier({"TOM": "Gemüse"})

        report = await service.classify_unknown(
            session, ["TOM."], merchant="ROSSMANN", classifier=stub
        )

        assert (report.skipped, report.classified) == (1, 0)
        assert stub.calls == 0

    async def test_entdoppelt_und_normalisiert_vor_dem_aufruf(self, session) -> None:
        """Zweimal derselbe Artikel auf einem Bon ist ein Token wert, nicht zwei."""
        stub = StubClassifier({"MUELLER FROOP": "Joghurt"})

        report = await service.classify_unknown(
            session, ["MUELLER FROOP", "müller froop", "MUELLER FROOP."], classifier=stub
        )

        assert report.requested == 1
        assert stub.seen_names == ["MUELLER FROOP"]
        assert report.classified == 1

    async def test_leere_eingabe_fragt_nicht(self, session) -> None:
        stub = StubClassifier({})

        report = await service.classify_unknown(session, ["...", " "], classifier=stub)

        assert report.requested == 0
        assert stub.calls == 0

    async def test_ohne_schluessel_ist_es_ein_expliziter_fehler(self, session) -> None:
        """Stumm nichts tun wäre die schlechtere Antwort."""
        with pytest.raises(service.ClassifierUnavailable):
            await service.classify_unknown(
                session, ["MILCH"], classifier=NoopClassifier()
            )


# ---------------------------------------------------------------------------
# Der Anbieter-Adapter — ohne Netz
# ---------------------------------------------------------------------------


VOKABULAR = ["Backwaren", "Getränke", "Käse", "Obst", "Wurst"]  # genau MIN_VOCABULARY


class TestSchema:
    def test_kategorien_werden_zum_enum(self) -> None:
        """Das Vokabular ist die Zusage, auf die sich der Rest verlässt."""
        schema = _schema(VOKABULAR)
        category = schema["properties"]["items"]["items"]["properties"]["category"]

        assert category["anyOf"][0]["enum"] == VOKABULAR
        assert {"type": "null"} in category["anyOf"]

    def test_leeres_woerterbuch_erlaubt_freie_benennung(self) -> None:
        """Sonst wäre der allererste Beleg nicht klassifizierbar."""
        category = _schema([])["properties"]["items"]["items"]["properties"]["category"]

        assert category == {"type": ["string", "null"]}

    def test_duennes_woerterbuch_erlaubt_ebenfalls_freie_benennung(self) -> None:
        """Eine Kategorie ist genauso unbrauchbar wie keine.

        Der Fall aus dem ersten echten Durchlauf: das Wörterbuch kannte nur
        "Käse", der Bon enthielt Ingwer — das enum ließ dem Modell nur `null`,
        und der bezahlte Aufruf brachte nichts.
        """
        for anzahl in range(MIN_VOCABULARY):
            category = _schema(VOKABULAR[:anzahl])["properties"]["items"]["items"][
                "properties"
            ]["category"]
            assert category == {"type": ["string", "null"]}, f"bei {anzahl} Kategorien"

    def test_zusatzfelder_sind_verboten(self) -> None:
        """Structured Outputs verlangt additionalProperties: false."""
        schema = _schema(["Käse"])
        assert schema["additionalProperties"] is False
        assert schema["properties"]["items"]["items"]["additionalProperties"] is False


class TestUserMessage:
    def test_haendler_nur_wenn_vorhanden(self) -> None:
        assert "Händler: Lidl" in _user_message(["A"], VOKABULAR, "Lidl")
        assert "Händler" not in _user_message(["A"], VOKABULAR, None)

    def test_bezeichnungen_und_vokabular_stehen_drin(self) -> None:
        msg = _user_message(["BADEJUNGE SCH"], VOKABULAR, None)
        assert "- Käse" in msg and "- Obst" in msg
        assert "BADEJUNGE SCH" in msg

    def test_aufbauphase_zeigt_bisheriges_als_vorlage(self) -> None:
        """Stil angleichen, ohne festzunageln."""
        msg = _user_message(["Bio Ingwer"], ["Käse"], None)
        assert "im Aufbau" in msg
        assert "- Käse" in msg
        assert "vergib eine neue" in msg


def _response(items: list[dict], *, stop_reason: str = "end_turn") -> SimpleNamespace:
    """Baut die Antwortform nach, die der Adapter auswertet."""
    import json

    return SimpleNamespace(
        stop_reason=stop_reason,
        stop_details=None,
        content=[SimpleNamespace(type="text", text=json.dumps({"items": items}))],
        usage=SimpleNamespace(input_tokens=100, output_tokens=50),
    )


class FakeMessages:
    def __init__(self, responses: list) -> None:
        self.responses = list(responses)
        self.requests: list[dict] = []

    async def create(self, **kwargs):
        self.requests.append(kwargs)
        result = self.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result


def _api_fehler(message: str) -> Exception:
    """Ein Fehler in der Form, die das SDK liefert: Meldung im ``body``."""
    exc = RuntimeError(f"Error code: 400 - {{'error': {{'message': {message!r}}}}}")
    exc.body = {"type": "error", "error": {"type": "invalid_request_error", "message": message}}
    return exc


def _mit_fake_client(monkeypatch, fake: FakeMessages, *, batch_size: int = 50):
    """Klassifizierer, dessen SDK-Client durch ``fake`` ersetzt ist.

    Greift am Import in ``classify()`` an, damit der echte Weg durch die
    Stapelschleife und die Fehlerbehandlung läuft — genau die Logik, um die es
    in diesen Tests geht.
    """
    import anthropic

    monkeypatch.setattr(
        anthropic, "AsyncAnthropic", lambda **kw: SimpleNamespace(messages=fake)
    )
    return ClaudeClassifier(api_key="x", model="claude-haiku-4-5", batch_size=batch_size)


class TestClaudeClassifier:
    async def _run(self, classifier: ClaudeClassifier, fake, names, **kwargs):
        # Der Adapter baut seinen Client selbst; hier wird nur der Aufruf
        # abgefangen, damit die Auswertung geprüft werden kann.
        async def _chunk(client, chunk, categories, merchant):
            return await ClaudeClassifier._classify_chunk(
                classifier, SimpleNamespace(messages=fake), chunk, categories, merchant
            )

        results = []
        for start in range(0, len(names), classifier.batch_size):
            results.extend(
                await _chunk(
                    None,
                    names[start : start + classifier.batch_size],
                    kwargs.get("categories", ["Käse"]),
                    kwargs.get("merchant"),
                )
            )
        return results

    async def test_liest_die_antwort_aus(self) -> None:
        fake = FakeMessages([_response([{"raw_name": "GOUDA", "category": "Käse"}])])
        c = ClaudeClassifier(api_key="x", model="claude-haiku-4-5")

        results = await self._run(c, fake, ["GOUDA"])

        assert results == [Classification(raw_name="GOUDA", category="Käse")]

    async def test_kategorie_ausserhalb_des_vokabulars_wird_verworfen(self) -> None:
        """Doppelt geprüft: das enum im Schema ist eine Zusage, keine Garantie."""
        fake = FakeMessages([_response([{"raw_name": "GOUDA", "category": "Erfunden"}])])
        c = ClaudeClassifier(api_key="x", model="claude-haiku-4-5")

        results = await self._run(c, fake, ["GOUDA"], categories=VOKABULAR)

        assert results == [Classification(raw_name="GOUDA", category=None)]

    async def test_in_der_aufbauphase_bleibt_eine_neue_kategorie_stehen(self) -> None:
        """Sonst wäre der Bootstrap-Zweig wirkungslos.

        Bei dünnem Wörterbuch darf das Modell frei benennen — die Gegenprüfung
        oben würde jede neue Kategorie sofort wieder verwerfen.
        """
        fake = FakeMessages([_response([{"raw_name": "Bio Ingwer", "category": "Gemüse"}])])
        c = ClaudeClassifier(api_key="x", model="claude-haiku-4-5")

        results = await self._run(c, fake, ["Bio Ingwer"], categories=["Käse"])

        assert results == [Classification(raw_name="Bio Ingwer", category="Gemüse")]

    async def test_ablehnung_liefert_nichts_statt_zu_werfen(self) -> None:
        fake = FakeMessages([_response([], stop_reason="refusal")])
        c = ClaudeClassifier(api_key="x", model="claude-haiku-4-5")

        assert await self._run(c, fake, ["GOUDA"]) == []

    async def test_stapelt_in_bloecken(self) -> None:
        fake = FakeMessages(
            [
                _response([{"raw_name": "A", "category": "Käse"}]),
                _response([{"raw_name": "B", "category": "Käse"}]),
            ]
        )
        c = ClaudeClassifier(api_key="x", model="claude-haiku-4-5", batch_size=1)

        results = await self._run(c, fake, ["A", "B"])

        assert len(fake.requests) == 2
        assert [r.raw_name for r in results] == ["A", "B"]

    async def test_teilausfall_verliert_nur_diesen_stapel(self, monkeypatch) -> None:
        """Kommt wenigstens ein Stapel durch, sind die anderen nur unbekannt."""
        fake = FakeMessages(
            [RuntimeError("API weg"), _response([{"raw_name": "B", "category": "Käse"}])]
        )
        c = _mit_fake_client(monkeypatch, fake, batch_size=1)

        out = await c.classify(["A", "B"], categories=["Käse"])

        assert [r.raw_name for r in out] == ["B"]

    async def test_totalausfall_wirft_statt_leer_zurueckzugeben(self, monkeypatch) -> None:
        """Der Fall „Guthaben leer" — und warum er nicht wie „nichts gefunden" aussehen darf.

        Kam kein einziger Stapel durch, ist eine leere Liste eine Lüge: der
        Aufrufer meldete „alles offen geblieben", als hätte sich das Modell
        nicht festlegen wollen.
        """
        fehler = _api_fehler("Your credit balance is too low to access the Anthropic API.")
        c = _mit_fake_client(monkeypatch, FakeMessages([fehler]), batch_size=50)

        with pytest.raises(ClassifierError) as exc:
            await c.classify(["A", "B"], categories=["Käse"])

        # Die Meldung der API, nicht der Stacktrace: sie benennt den nächsten Schritt.
        assert "credit balance is too low" in str(exc.value)

    async def test_meldung_faellt_auf_den_str_zurueck(self, monkeypatch) -> None:
        """Ohne verwertbaren Body bleibt immer noch etwas Lesbares übrig."""
        c = _mit_fake_client(monkeypatch, FakeMessages([RuntimeError("Verbindung weg")]))

        with pytest.raises(ClassifierError, match="Verbindung weg"):
            await c.classify(["A"], categories=["Käse"])

    async def test_request_traegt_schema_und_modell(self) -> None:
        fake = FakeMessages([_response([])])
        c = ClaudeClassifier(api_key="x", model="claude-haiku-4-5")

        await self._run(c, fake, ["GOUDA"], categories=["Käse"])

        (request,) = fake.requests
        assert request["model"] == "claude-haiku-4-5"
        assert request["output_config"]["format"]["type"] == "json_schema"
        # Kein cache_control: der Prefix liegt weit unter der Mindestlänge, die
        # Haiku 4.5 zum Cachen braucht (4096 Token).
        assert "cache_control" not in request


# ---------------------------------------------------------------------------
# POST /api/aliases/classify
# ---------------------------------------------------------------------------


class TestClassifyEndpoint:
    async def test_ohne_schluessel_503(self, client) -> None:
        response = await client.post(
            "/api/aliases/classify", json={"names": ["MILCH"]}, headers=AUTH
        )

        assert response.status_code == 503
        assert "ANTHROPIC_API_KEY" in response.json()["detail"]

    async def test_ohne_token_401(self, client) -> None:
        response = await client.post("/api/aliases/classify", json={"names": ["MILCH"]})
        assert response.status_code == 401

    async def test_leere_liste_ist_422(self, client) -> None:
        response = await client.post(
            "/api/aliases/classify", json={"names": []}, headers=AUTH
        )
        assert response.status_code == 422

    async def test_schreibt_vorschlaege_und_meldet_sie(
        self, client, session, monkeypatch
    ) -> None:
        stub = StubClassifier({"BADEJUNGE SCH": "Käse", "XYZ": None})
        monkeypatch.setattr(service, "get_classifier", lambda: stub)

        response = await client.post(
            "/api/aliases/classify",
            json={"names": ["BADEJUNGE SCH.", "XYZ"], "merchant": "Lidl"},
            headers=AUTH,
        )

        assert response.status_code == 200
        body = response.json()
        assert (body["requested"], body["classified"], body["undecided"]) == (2, 1, 1)
        assert body["model"] == "stub"
        (result,) = body["results"]
        assert result["category"] == "Käse"
        assert result["origin"] == ORIGIN_LLM
        assert result["confirmed_at"] is None
