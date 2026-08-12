"""**Kategorien**: das Fach, in das eine ganze Buchung fällt.

Die Oberfläche kennt zwei Begriffe, und sie meinen verschiedene Dinge:

* **Kategorie** — „was war das für ein Einkauf?", Antwort: ``Lebensmittel``.
  Hängt an der Buchung, also an ``transactions.category``. Das ist dieses Modul.
* **Warengruppe** — „was ist ``BADEJUNGE SCH.``?", Antwort: ``Käse``. Hängt an
  einer einzelnen Belegposition, also an ``product_aliases`` bzw.
  ``line_items.category``. Das ist ``app/services/aliases.py``.

Beide Spalten heißen in der DB ``category`` — Code und API sind englisch, die
Labels deutsch, wie bei ``merchant``/„Händler". Wer im Code arbeitet, muss die
Ebenen deshalb am Tabellennamen auseinanderhalten, nicht am Spaltennamen.

Die Vokabulare bleiben getrennt, und zwar aus einem konkreten Grund:
``aliases.known_categories()`` füttert nicht nur eine ``datalist``, sondern auch
das ``enum`` der LLM-Klassifizierung. Stünde „Lebensmittel" darin, böte das
Modell es für einzelne Bonzeilen an — ein Wert, der für eine Position nie
richtig ist und den dort niemand mehr los wird.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction
from app.models.user_category import UserCategory

# Der Startbestand, mit dem Migration 0010 die **bestehenden** Konten geseedet
# hat. Seither ist er Geschichte und kein Vokabular mehr: neue Konten fangen
# leer an, und was jemand tippt, gehört ihm.
#
# Die Liste steht trotzdem hier, weil die Migration sie festhält und weil
# ``tests/test_categories.py`` prüft, dass ``MERCHANT_CATEGORIES`` in nichts
# hineinzeigt, was es nie gab. Wer sie erweitert, erweitert damit **nichts** —
# der Seed ist gelaufen. Ein neuer Eintrag müsste als eigene Migration in die
# Tabelle, und ob das eine gute Idee ist, ist genau die Frage, die unter
# „Bewusst nicht gebaut" mit nein beantwortet ist.
BASE_CATEGORIES: tuple[str, ...] = (
    "Drogerie",
    "Freizeit",
    "Gesundheit",
    "Haushalt",
    "Kleidung",
    "Lebensmittel",
    "Restaurant",
    "Technik",
    "Transport",
)

# Händler-Stichwort → Kategorie. Nur für die Vorbelegung der Formulare.
#
# Das ist ein Vorschlag, keine Wahrheit — derselbe Rang wie das gedruckte Minus
# beim Gutschrift-Häkchen: der Wert landet ausschließlich in einem leeren Feld
# und ist überschreibbar. Ein Fehlgriff kostet einen Tastendruck.
#
# Zwei Eigenschaften der Schlüssel sind nicht kosmetisch:
#
# * **Kleingeschrieben und ASCII** (``mueller``, nicht ``Müller``). Der Abgleich
#   läuft im Browser (``App.guessCategory`` in ``base.html``), damit es keine
#   zweite Kopie von ``aliases.normalize()`` gibt. Dort wird der eingetippte
#   Händler kleingeschrieben und umlautgefaltet; ein Schlüssel mit Umlaut würde
#   danach nie mehr treffen.
# * **Ganze Wörter.** Der Abgleich setzt Wortgrenzen — sonst schluckt ``dm``
#   jedes „Edmund" und ``jet`` jedes „Jetzt". Dieselbe Regel wie bei den
#   Stoppwörtern im Zeilenparser.
MERCHANT_CATEGORIES: dict[str, str] = {
    # Lebensmittel
    "aldi": "Lebensmittel",
    "alnatura": "Lebensmittel",
    "baeckerei": "Lebensmittel",
    "combi": "Lebensmittel",
    "denns": "Lebensmittel",
    "edeka": "Lebensmittel",
    "famila": "Lebensmittel",
    "getraenkemarkt": "Lebensmittel",
    "globus": "Lebensmittel",
    "kaufland": "Lebensmittel",
    "lidl": "Lebensmittel",
    "marktkauf": "Lebensmittel",
    "metzgerei": "Lebensmittel",
    "nahkauf": "Lebensmittel",
    "netto": "Lebensmittel",
    "norma": "Lebensmittel",
    "penny": "Lebensmittel",
    "rewe": "Lebensmittel",
    "supermarkt": "Lebensmittel",
    "tegut": "Lebensmittel",
    "wochenmarkt": "Lebensmittel",
    # Drogerie
    "budni": "Drogerie",
    "dm": "Drogerie",
    "mueller": "Drogerie",
    "rossmann": "Drogerie",
    # Gesundheit
    "apotheke": "Gesundheit",
    "praxis": "Gesundheit",
    "zahnarzt": "Gesundheit",
    # Restaurant
    "bistro": "Restaurant",
    "burger king": "Restaurant",
    "cafe": "Restaurant",
    "doener": "Restaurant",
    "five guys": "Restaurant",
    "imbiss": "Restaurant",
    "kfc": "Restaurant",
    "lieferando": "Restaurant",
    "mcdonald": "Restaurant",
    "pizzeria": "Restaurant",
    "restaurant": "Restaurant",
    "starbucks": "Restaurant",
    "subway": "Restaurant",
    # Transport
    "agip": "Transport",
    "aral": "Transport",
    "bahn": "Transport",
    "bvg": "Transport",
    "esso": "Transport",
    "flixbus": "Transport",
    "hvv": "Transport",
    "jet": "Transport",
    "mvg": "Transport",
    "shell": "Transport",
    "tankstelle": "Transport",
    # Haushalt
    "action": "Haushalt",
    "bauhaus": "Haushalt",
    "hagebau": "Haushalt",
    "hornbach": "Haushalt",
    "ikea": "Haushalt",
    "obi": "Haushalt",
    "tedi": "Haushalt",
    "toom": "Haushalt",
    "woolworth": "Haushalt",
    # Technik
    "conrad": "Technik",
    "cyberport": "Technik",
    "media markt": "Technik",
    "mediamarkt": "Technik",
    "notebooksbilliger": "Technik",
    "saturn": "Technik",
    # Kleidung
    "c&a": "Kleidung",
    "deichmann": "Kleidung",
    "h&m": "Kleidung",
    "kik": "Kleidung",
    "primark": "Kleidung",
    "zalando": "Kleidung",
    "zara": "Kleidung",
    # Freizeit
    "cinemaxx": "Freizeit",
    "cineplex": "Freizeit",
    "kino": "Freizeit",
    "netflix": "Freizeit",
    "spotify": "Freizeit",
    "steam": "Freizeit",
    "thalia": "Freizeit",
}


async def transaction_categories(session: AsyncSession, user_id: uuid.UUID) -> list[str]:
    """Das Vokabular für die ``datalist`` — **eines Benutzers**.

    Zwei Quellen, beide auf denselben Menschen gefiltert: sein Startbestand aus
    ``user_categories`` und alles, was er selbst schon einmal vergeben hat. Wer
    etwas Neues tippt, hat es damit angelegt; dafür braucht es weiterhin keine
    Verwaltung, weil die zweite Quelle das von allein nachzieht.

    ``user_id`` ist Pflichtparameter und hat bewusst keinen Vorgabewert. Diese
    Funktion stand bis August 2026 ohne Filter da und zeigte die Fächer aller
    Konten auf diesem Host — die Sorte Fehler, die mit einem einzigen
    Testkonto in keiner Antwort falsch aussieht. Ein Default hätte genau das
    wieder möglich gemacht; so scheitert ein vergessener Aufruf beim Import.

    Anders als bei den Warengruppen (``aliases.known_categories()``) gibt es
    hier keine Bestätigung, die zu berücksichtigen wäre: eine Kategorie steht
    nur an einer Buchung, und eine Buchung legt immer ein Mensch an.
    """
    eigene = await session.scalars(
        select(Transaction.category)
        .where(Transaction.user_id == user_id, Transaction.category.is_not(None))
        .distinct()
    )
    startbestand = await session.scalars(
        select(UserCategory.name).where(UserCategory.user_id == user_id)
    )
    return sorted({*startbestand, *eigene})


def merchant_categories_for(vokabular: list[str]) -> dict[str, str]:
    """Die Händlertabelle, beschnitten auf das Vokabular des Benutzers.

    ``MERCHANT_CATEGORIES`` schlägt deutsche Kategorienamen vor. Ungefiltert
    trüge der Vorschlag „Lebensmittel" in ein spanisches Konto, das gerade
    dabei ist, sich ``Alimentación`` aufzubauen — und zwar nicht als Anzeige,
    sondern als Wert in der Datenbank, wo er bleibt.

    Deshalb wird nur vorgeschlagen, was der Benutzer **schon führt**. Das
    begrenzt sich von selbst: ein leeres Konto bekommt gar keine Vorschläge,
    und mit jedem getippten Fach schalten sich die passenden Händler frei. Es
    ist derselbe Rang wie das gedruckte Minus beim Gutschrift-Häkchen — ein
    Vorschlag darf ausbleiben, er darf nur nichts erfinden.
    """
    bekannt = set(vokabular)
    return {key: cat for key, cat in MERCHANT_CATEGORIES.items() if cat in bekannt}
