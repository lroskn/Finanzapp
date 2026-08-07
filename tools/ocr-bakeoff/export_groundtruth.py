#!/usr/bin/env python3
"""Gebuchte Belege als Ground-Truth-Dateien exportieren.

    docker compose exec api python tools/ocr-bakeoff/export_groundtruth.py

Der Punkt: **die Ground Truth fällt im Betrieb von selbst an.** Wenn auf der
Prüfseite ein Beleg bestätigt wird, sind die Positionen von Hand eingetippt und
gegen den Endbetrag geprüft — genau das, was der Bake-off als Wahrheit braucht.
Damit kostet ein Nachlauf in ein paar Wochen keine Transkription mehr, sondern
einen Befehl, und misst über 20–30 Bons statt über drei.

Das ist wichtig, weil die Entscheidung für docTR auf drei Bons steht und der
gesamte Vorsprung von genau einem davon kommt — dem zerknitterten.

Exportiert wird **nur**, was die Metrik braucht: Händler, Artikelzeilen,
Preise. Uhrzeit, Bon-Nummer und Kartendaten bleiben draußen, wie bei den drei
von Hand geschriebenen Dateien auch.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

# Das Skript liegt zwei Ebenen unter der Repo-Wurzel und wird direkt als Datei
# aufgerufen (nicht als Modul), deshalb steht dort nur sein eigenes Verzeichnis
# im Suchpfad und 'app' wäre nicht importierbar.
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import selectinload  # noqa: E402

from app.db.session import get_sessionmaker  # noqa: E402
from app.models.attachment import Attachment  # noqa: E402
from app.models.transaction import Transaction  # noqa: E402

ZIEL = Path(__file__).parent / "groundtruth"

# Unterhalb dieser Dateigröße ist es kein Belegfoto.
#
# Die Zahl ist gegriffen, der Grund nicht: in der Entwicklungsdatenbank steht
# eine gebuchte "REWE"-Buchung über drei Positionen, die an einem 69 Byte großen
# Test-PNG hängt. Als Ground Truth exportiert würde daraus ein Bon, auf dem jede
# Engine zwangsläufig 0 von 3 holt — und der Messwert wäre still falsch, ohne
# dass irgendwo etwas nach einem Fehler aussieht. Ein echtes Handyfoto liegt bei
# mehreren MB; 50 KB trennt das mit reichlich Abstand nach unten.
MIN_BILDGROESSE = 50_000


async def export(force: bool = False) -> int:
    sessionmaker = get_sessionmaker()
    geschrieben = 0
    uebersprungen = 0

    async with sessionmaker() as session:
        # Belege mit Buchung: nur die tragen geprüfte Positionen. Ein Beleg ohne
        # Buchung ist gerade das, was noch auf der Prüfseite wartet.
        stmt = (
            select(Attachment)
            .join(Transaction, Attachment.transaction_id == Transaction.id)
            .options(selectinload(Attachment.transaction).selectinload(Transaction.line_items))
            .order_by(Attachment.created_at)
        )
        for attachment in (await session.scalars(stmt)).all():
            transaction = attachment.transaction
            if transaction is None or not transaction.line_items:
                # Ohne Positionen gibt es nichts zu messen. Positionen sind
                # freiwillig (siehe CLAUDE.md) — solche Buchungen sind für den
                # Bake-off wertlos, aber kein Fehler.
                uebersprungen += 1
                continue

            ziel = ZIEL / f"{attachment.sha256}.json"
            if ziel.exists() and not force:
                # Von Hand geschriebene Dateien nicht überschreiben.
                uebersprungen += 1
                continue

            # Ohne Bild ist nichts zu messen: die Retention löscht Dateien und
            # setzt file_path auf NULL, die Zeile bleibt stehen.
            bild = Path(attachment.file_path) if attachment.file_path else None
            if bild is None or not bild.exists():
                uebersprungen += 1
                continue
            if bild.stat().st_size < MIN_BILDGROESSE:
                print(
                    f"  ÜBERSPRUNGEN {attachment.sha256[:12]}…: Bild ist nur "
                    f"{bild.stat().st_size} Bytes groß, das ist kein Belegfoto",
                    file=sys.stderr,
                )
                uebersprungen += 1
                continue

            # Beträge sind in der DB vorzeichenbehaftet (negativ = Ausgabe). Die
            # Ground Truth misst OCR und nimmt sie unsigniert, so wie sie auf
            # dem Bon gedruckt stehen — das Vorzeichen kommt nicht vom Bon.
            #
            # line_items.name ist bei Belegpositionen der Rohtext, so wie er
            # gedruckt wurde — genau das, wonach die Metrik sucht. Positionen
            # ohne Namen oder ohne Betrag sind für sie unbrauchbar; beide
            # Spalten sind nullable.
            posten = [
                item
                for item in transaction.line_items
                if item.name and item.total_cents is not None
            ]
            if len(posten) != len(transaction.line_items):
                print(
                    f"  ÜBERSPRUNGEN {attachment.sha256[:12]}…: Positionen ohne "
                    f"Name oder Betrag",
                    file=sys.stderr,
                )
                uebersprungen += 1
                continue

            # Geprüft wird **mit** Vorzeichen — das ist die Klammer, die auch der
            # Buchungs-Endpunkt zieht (sonst 422). Mit Beträgen zu prüfen wäre
            # falsch: eine Gutschrift ist positiv, alles andere negativ, und bei
            # einer Pfandrückgabe von 0,25 lägen Betragssumme und Buchungsbetrag
            # um 0,50 auseinander, obwohl beide stimmen.
            signiert = sum(item.total_cents for item in posten)
            if signiert != transaction.amount_cents:
                print(
                    f"  ÜBERSPRUNGEN {attachment.sha256[:12]}…: Positionen ergeben "
                    f"{signiert}, Buchung sagt {transaction.amount_cents}",
                    file=sys.stderr,
                )
                uebersprungen += 1
                continue

            # Preise unsigniert, so wie sie auf dem Papier stehen: die Metrik
            # sucht nach dem gedruckten Text. Das Vorzeichen kommt nicht vom Bon.
            lines = [
                {"raw_name": item.name, "price_cents": abs(item.total_cents)}
                # position ist nullable; None sortiert nicht gegen int.
                for item in sorted(posten, key=lambda i: (i.position is None, i.position or 0))
            ]
            daten = {
                "sha256": attachment.sha256,
                "merchant": transaction.merchant or "unbekannt",
                "photo": {"notes": "aus gebuchtem Beleg exportiert"},
                # Summe der gedruckten Beträge, nicht der Buchungsbetrag. Bei
                # Belegen mit Gutschrift sind das zwei verschiedene Zahlen, und
                # die Metrik prüft gegen die gedruckten Zeilen.
                "total_cents": sum(line["price_cents"] for line in lines),
                "gebucht_cents": transaction.amount_cents,
                "lines": lines,
                "unpriced_rows": [],
                "quelle": "export_groundtruth.py",
            }

            try:
                ZIEL.mkdir(parents=True, exist_ok=True)
                ziel.write_text(json.dumps(daten, indent=2, ensure_ascii=False), encoding="utf-8")
            except OSError as err:
                # Der Container läuft als uid 1000, das Repo gehört auf dem Host
                # root. Als Traceback sieht das nach einem Programmfehler aus.
                print(
                    f"Schreiben nach {ZIEL} nicht möglich: {err}\n"
                    f"Mit Schreibrechten aufrufen:\n"
                    f"  docker compose exec -u root api "
                    f"python tools/ocr-bakeoff/export_groundtruth.py",
                    file=sys.stderr,
                )
                return 1
            print(f"  {daten['merchant']:<14} {len(lines):>2} Zeilen → {ziel.name}")
            geschrieben += 1

    print(f"\n{geschrieben} exportiert, {uebersprungen} übersprungen.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(export(force="--force" in sys.argv)))
