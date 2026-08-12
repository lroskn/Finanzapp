"""**Zahlarten**: sechs Werte, die die App selbst erfunden hat.

Das ist die Ausnahme zu „Übersetzt wird die Oberfläche, nicht die Daten" —
und zwar eine, die die Regel bestätigt. Kategorien und Warengruppen bleiben
unübersetzt, weil ein *Mensch* sie eingetippt hat: übersetzt fiele derselbe
Einkauf je nach Sprache in zwei Ringsegmente. Die Zahlart tippt niemand, sie
steht als geschlossene Liste im Formular. Damit ist sie dieselbe Sorte Text
wie die Resteimer der Auswertung („Sonstiges", „ohne Warengruppe"), die längst
übersetzt werden.

Der Umbau ist deshalb der klassische Schnitt zwischen **Wert und Etikett**:

* in ``transactions.payment_method`` und ``subscriptions.payment_method``
  steht ab Migration 0009 ein Schlüssel aus :data:`PAYMENT_METHODS`,
* angezeigt wird, was der Katalog unter ``payment.<schlüssel>`` dazu sagt.

Die Spalte bleibt trotzdem **Freitext**, und das ist Absicht: über die API
schreiben iPhone-Shortcuts und ``curl``, und ein 422 auf einen unbekannten
Wert wäre eine Sperre für einen Nebenschauplatz. Beim Lesen ist
:func:`label` deshalb nachsichtig und reicht Unbekanntes roh durch — dieselbe
Aufteilung wie bei ``i18n.normalize()``: tolerant beim Lesen, eng beim
Schreiben aus dem Formular.

``girocard`` steht in allen drei Sprachen so da. Es ist ein Produktname und
keine Beschriftung — dieselbe Zurückhaltung, mit der die Adressen deutsch
bleiben.
"""

from __future__ import annotations

from app import i18n

# Reihenfolge ist die Reihenfolge im Formular: das Häufigste zuerst.
PAYMENT_METHODS: tuple[str, ...] = (
    "girocard",
    "cash",
    "credit_card",
    "paypal",
    "transfer",
    "direct_debit",
)

# Die Prüfseite bietet **kein** „Überweisung" an, und das steht so, seit beide
# Listen entstanden sind: zu einer Überweisung gibt es selten einen Bon zum
# Abfotografieren. Der Unterschied ist eine Aussage über die Seite und keine
# vergessene Zeile — abgeleitet statt zweitgeschrieben, damit eine siebte
# Zahlart nicht in der einen Liste landet und in der anderen fehlt.
RECEIPT_PAYMENT_METHODS: tuple[str, ...] = tuple(
    key for key in PAYMENT_METHODS if key != "transfer"
)

# Was bis Migration 0009 in der Spalte stand. Der Schlüssel ist
# kleingeschrieben, weil hier nur die sechs Werte auflaufen, die die App
# selbst gedruckt hat — eine Umlautfaltung wie in ``aliases.normalize()``
# braucht es dafür nicht, „Überweisung" schreibt kein Mensch von Hand anders.
#
# Die Tabelle überlebt die Migration bewusst: Shortcuts und Skripte schicken
# weiter „Bargeld", weil sie gegen die alte Oberfläche gebaut wurden. Ohne
# diesen Rückweg entstünde neben ``cash`` ein zweiter Wert für dieselbe Karte,
# und die Buchungsliste zeigte zwei Zahlarten, wo eine gemeint ist.
LEGACY_LABELS: dict[str, str] = {
    "girocard": "girocard",
    "bargeld": "cash",
    "kreditkarte": "credit_card",
    "paypal": "paypal",
    "überweisung": "transfer",
    "ueberweisung": "transfer",
    "lastschrift": "direct_debit",
}


def canonical(value: str | None) -> str | None:
    """Den gespeicherten Wert auf einen Schlüssel bringen, wenn es einen gibt.

    Bekannt heißt: einer der sechs Schlüssel oder eine der sechs deutschen
    Beschriftungen von vor Migration 0009. **Alles andere kommt unverändert
    zurück** — die Spalte ist Freitext, und eine stille Umschreibung von etwas,
    das jemand bewusst so geschrieben hat, wäre schlimmer als ein fremder Wert
    in der Liste.
    """
    if value is None:
        return None
    stripped = value.strip()
    if stripped in PAYMENT_METHODS:
        return stripped
    return LEGACY_LABELS.get(stripped.lower(), stripped)


def label(value: str | None, lang: str, empty: str = "—") -> str:
    """Die Beschriftung für die Anzeige.

    Unbekanntes geht roh durch: was über die API hereinkam, steht in der Liste
    so da, wie es geschickt wurde. Ein Platzhalter („unbekannt") wäre an der
    Stelle eine Behauptung über Daten, die die App nicht kennt.
    """
    if not value:
        return empty
    if value in PAYMENT_METHODS:
        return i18n.t(f"payment.{value}", lang)
    return value
