"""Deutscher Katalog — die Referenz.

Deutsch ist die Ausgangssprache dieser App: die Sätze hier sind die
ursprünglichen, ``en`` und ``es`` sind daraus übersetzt. Wer einen Text ändert,
ändert ihn hier zuerst und zieht die beiden anderen nach — ``tests/test_i18n.py``
besteht auf gleiche Schlüsselmengen und meldet sich, wenn einer fehlt.

Zwei Konventionen:

* Schlüssel auf ``_html`` dürfen Markup enthalten und werden im Template mit
  ``|safe`` ausgegeben. Nur für Sätze, in denen ein ``<code>`` oder ``<strong>``
  mitten im Fließtext steht — der Satz auseinandergerissen in drei Schlüssel
  wäre nicht übersetzbar, weil die Wortstellung sich zwischen den Sprachen
  ändert.
* Schlüssel auf ``.one``/``.other`` werden über ``count`` gebeugt. Alle drei
  Sprachen unterscheiden genau diese zwei Formen.
"""

from __future__ import annotations

MESSAGES: dict[str, str] = {
    # --------------------------------------------------------------- Rahmen
    "app.title": "Finanzen",
    "nav.report": "Auswertung",
    "nav.transactions": "Buchungen",
    "nav.shared": "Geteilt",
    "nav.new": "Erfassen",
    "nav.review": "Prüfen",
    "nav.subscriptions": "Abos",
    "nav.settings": "Einstellungen",
    # ---------------------------------------------------------- Wiederkehrend
    "common.close": "Schließen",
    "common.cancel": "Abbrechen",
    "common.copy": "Kopieren",
    "common.date": "Datum",
    "common.amount": "Betrag",
    "common.merchant": "Händler",
    "common.category": "Kategorie",
    "common.group": "Warengruppe",
    "common.payment_method": "Zahlart",
    "common.source": "Quelle",
    # Zahlarten. Die einzigen *Werte* aus der Datenbank, die übersetzt werden —
    # sie stammen aus einer geschlossenen Liste im Formular und nicht aus einer
    # Tastatur, siehe app/services/payment_methods.py. In der Spalte steht seit
    # Migration 0009 der Schlüssel, hier steht das Etikett dazu.
    # „girocard" bleibt überall girocard: Produktname, keine Beschriftung.
    "payment.girocard": "girocard",
    "payment.cash": "Bargeld",
    "payment.credit_card": "Kreditkarte",
    "payment.paypal": "PayPal",
    "payment.transfer": "Überweisung",
    "payment.direct_debit": "Lastschrift",
    "common.qty": "Menge",
    "common.unit": "Einzel",
    "common.total": "Summe",
    "common.note": "Notiz",
    "common.optional": "optional",
    "common.expense": "Ausgabe",
    "common.income": "Einnahme",
    "common.refund": "Erstattung",
    "common.sign_group": "Vorzeichen",
    "common.receipt_name": "Bezeichnung vom Beleg",
    "common.receipt_total": "Belegsumme",
    "common.footer_tz": "Zeiten in {tz}",
    "common.footer_cents": "Beträge in Cent gespeichert",
    # Beispielwerte in Platzhaltern. Die drei unteren bleiben in allen Sprachen
    # gleich: sie zeigen *Daten* (eine Warengruppe, eine Kategorie, eine
    # Bonzeile), und die stehen als Freitext in einer Tabelle, die sich alle
    # Benutzer teilen. Ein übersetztes Beispiel lüde dazu ein, dasselbe Fach
    # ein zweites Mal unter anderem Namen anzulegen — siehe app/i18n/__init__.py.
    "example.amount": "19,99",
    "example.receipt_total": "78,40",
    "example.merchant": "Rewe",
    "example.public_id": "z. B. K7M2Q",
    "example.raw_name": "BADEJUNGE SCH.",
    "example.group": "Käse",
    "example.category": "Lebensmittel",
    # ------------------------------------------------------------- Anmelden
    "login.title": "Anmelden",
    "login.subtitle": "Finanzen · nur im Tailnet erreichbar",
    "login.account": "Konto",
    "login.handle": "Anmeldename",
    "login.password": "Passwort",
    "login.submit": "Anmelden",
    "login.no_account": "Kein Konto? Konten legt der Betreiber auf der Kommandozeile an:",
    # -------------------------------------------------------- Buchungsliste
    "transactions.title": "Letzte Buchungen",
    "transactions.subtitle": (
        "Die {count} neuesten Einträge, nach Buchungsdatum sortiert. "
        "Zeilen mit Elementen lassen sich anklicken."
    ),
    "transactions.subtitle_empty": "Noch nichts erfasst.",
    "transactions.show_items": "Elemente anzeigen",
    "transactions.shared": "geteilt",
    "transactions.shared_title": "Bereits geteilt",
    "transactions.share": "teilen",
    "transactions.booking": "Buchung",
    "transactions.dialog_label": "Elemente der Buchung",
    "transactions.source_shared": "geteilt",
    "transactions.from_person": "von {name}",
    "transactions.of_amount": "von {amount}",
    "transactions.my_part": "Mein Anteil",
    "transactions.shared_with": "Mit {name} geteilt: {amount}",
    "transactions.empty": "Noch nichts da —",
    "transactions.empty_link": "jetzt etwas erfassen",
    "transactions.edit": "bearbeiten",
    "items.count.one": "{count} Element",
    "items.count.other": "{count} Elemente",
    # ------------------------------------------------------- Buchung ändern
    "edit.title": "Buchung bearbeiten",
    "edit.submit": "Speichern",
    "edit.amount_label": "Betrag",
    "edit.amount_hint": "Ohne Vorzeichen — Ausgabe oder Einnahme steht daneben.",
    "edit.delete_legend": "Buchung löschen",
    "edit.delete_start": "Löschen …",
    "edit.delete_confirm": "Endgültig löschen",
    "edit.delete_cancel": "Doch nicht",
    # -------------------------------------------------------------- Prüfen
    "review.title": "Prüfen",
    "review.subtitle.one": (
        "{count} Beleg ohne Buchung. Was das OCR unsicher fand, steht oben."
    ),
    "review.subtitle.other": (
        "{count} Belege ohne Buchung. Was das OCR unsicher fand, steht oben."
    ),
    "review.nothing_open": "Nichts offen — jeder hochgeladene Beleg ist gebucht.",
    "review.uploaded": "Hochgeladen",
    "review.receipt": "Beleg",
    "review.status": "Status",
    "review.image": "Bild",
    "review.image_present": "vorhanden",
    "review.image_purged": "geräumt",
    "review.empty": "Nichts zu prüfen —",
    "review.empty_link": "Beleg hochladen",
    "review.footer": "Ein Beleg verlässt diese Liste, sobald er gebucht ist",
    # ------------------------------------------------------- Beleg prüfen
    "review_detail.title": "Beleg prüfen",
    "review_detail.uploaded_at": "hochgeladen {datetime}",
    "review_detail.already_booked": (
        "Dieser Beleg ist bereits gebucht: {amount} bei {merchant}, {datetime}."
    ),
    "review_detail.to_overview": "Zur Übersicht",
    "review_detail.image_alt": "Belegbild",
    "review_detail.image_loading": "Bild wird geladen…",
    "review_detail.total_label": "Belegsumme in Euro",
    "review_detail.total_hint": "Die gedruckte SUMME, ohne Vorzeichen.",
    "review_detail.booked_at": "Zeitpunkt laut Beleg",
    "review_detail.booked_at_hint": "Ortszeit deines Kontos, gespeichert wird UTC.",
    "review_detail.category_hint_html": (
        "Gilt für den <em>ganzen</em> Beleg und steht später in der Buchungsliste. "
        "Was die einzelne Bonzeile ist, ist ihre Warengruppe — die Spalte unten. "
        "Wird aus dem Händler vorgeschlagen, solange das Feld leer ist."
    ),
    "review_detail.legend_items": "Elemente",
    "review_detail.unit_currency": "Einzel €",
    "review_detail.total_currency": "Summe €",
    "review_detail.credit_short": "Gut",
    "review_detail.credit_title": "Gutschrift: Pfandrückgabe, Rabatt, Coupon",
    "review_detail.learn_short": "Wb",
    "review_detail.learn_title": "Diese Zuordnung ins Wörterbuch übernehmen",
    "review_detail.add_row": "Element hinzufügen",
    "review_detail.add_rest": "Restbetrag als eigenes Element",
    "review_detail.reload_ocr": "Vorschlag neu laden",
    "review_detail.reload_ocr_title": (
        "Verwirft die Tabelle und übernimmt den Vorschlag aus dem Belegbild neu"
    ),
    "review_detail.classify": "Unbekannte einsortieren",
    "review_detail.classify_title": (
        "Schickt die Bezeichnungen ohne Warengruppe an das Sprachmodell. Es kommen "
        "Vorschläge zurück, keine gesetzten Warengruppen."
    ),
    "review_detail.sum_items": "Elemente:",
    "review_detail.sum_receipt": "Beleg:",
    "review_detail.items_hint": (
        "Elemente sind freiwillig — ohne sie wird nur die Belegsumme gebucht. "
        "Gibst du welche an, müssen sie exakt aufgehen; ein vergessenes Element "
        "fällt so hier auf und nicht Monate später in einer Auswertung."
    ),
    "review_detail.submit": "Beleg buchen",
    # ------------------------------------------------------------- Erfassen
    "new.title": "Erfassen",
    "new.subtitle": "Buchung anlegen oder Belegbild hochladen.",
    "new.legend_transaction": "Buchung",
    "new.amount_label": "Betrag in Euro",
    "new.booked_at": "Zeitpunkt",
    "new.booked_at_hint": (
        "Leer lassen für jetzt. Eingabe ist Ortszeit deines Kontos und wird nach UTC umgerechnet."
    ),
    "new.submit": "Buchung anlegen",
    "new.legend_receipt": "Beleg",
    "new.files": "Bild oder Bilder",
    "new.upload": "Hochladen",
    "new.dedupe_hint": (
        "Dedupliziert über den sha256 des Inhalts — dasselbe Bild zweimal "
        "hochzuladen legt nichts Neues an."
    ),
    # -------------------------------------------------------------- Geteilt
    "shared.title": "Geteilt",
    "shared.subtitle": (
        "Wer wem was schuldet. Geteilte Buchungen bleiben in der Auswertung dessen, "
        "der sie erfasst hat — hier steht nur der Ausgleich daneben."
    ),
    "shared.owes_you": "{name} schuldet dir",
    "shared.you_owe": "Du schuldest {name}",
    "shared.settled_up": "{name} — ausgeglichen",
    "shared.open_count.one": "1 offener Posten",
    "shared.open_count.other": "{count} offene Posten",
    "shared.open": "Offen",
    "shared.with_whom": "Mit wem",
    "shared.transaction": "Buchung",
    "shared.split": "Aufteilung",
    "shared.mode_even": "50/50",
    "shared.mode_full": "voll",
    "shared.item_subset": "{count} von {total} Elementen",
    "shared.mode_reverse": "übernommen",
    "shared.settle": "beglichen",
    "shared.revoke_title": "Teilung zurücknehmen",
    "shared.none_open": "Nichts offen. Buchungen teilst du in der",
    "shared.none_open_link": "Buchungsliste",
    "shared.already_settled": "Bereits beglichen ({count})",
    "shared.unsettle": "doch nicht",
    # --- Abos ------------------------------------------------------------
    # „Abo" ist wie „Element" ein Oberflächenwort: der Code sagt weiterhin
    # ``subscription``. Die Beispiele in Platzhaltern (Netflix) bleiben in
    # allen Sprachen gleich — es sind Daten, keine Oberfläche.
    "subs.title": "Abos",
    "subs.subtitle": (
        "Wiederkehrende Buchungen. Sie entstehen von selbst, sobald sie fällig "
        "sind — beim nächsten Aufruf dieser Seite."
    ),
    "subs.monthly_total": "Fixkosten pro Monat",
    "subs.monthly_income": "Wiederkehrende Einnahmen",
    "subs.count.one": "1 Abo",
    "subs.count.other": "{count} Abos",
    "subs.add": "Abo anlegen",
    "subs.none": "Noch kein Abo angelegt.",
    "subs.next_due": "nächste am {date}",
    "subs.no_next_due": "keine weitere fällig",
    "subs.open_count.one": "1 offene Fälligkeit",
    "subs.open_count.other": "{count} offene Fälligkeiten",
    "subs.paused": "pausiert",
    "subs.ended": "endet {date}",
    "subs.shared_with": "geteilt mit {name}",
    "subs.rhythm_week.one": "wöchentlich",
    "subs.rhythm_week.other": "alle {count} Wochen",
    "subs.rhythm_month.one": "monatlich",
    "subs.rhythm_month.other": "alle {count} Monate",
    "subs.rhythm_year.one": "jährlich",
    "subs.rhythm_year.other": "alle {count} Jahre",
    # --- Formular ---
    "subs.form_new": "Neues Abo",
    "subs.form_edit": "Abo ändern",
    "subs.f_name": "Name",
    "subs.f_name_hint": "z. B. Netflix",
    "subs.f_merchant": "Händler in der Buchung",
    "subs.f_merchant_hint": "leer = wie der Name",
    "subs.f_amount": "Betrag",
    "subs.f_sign_out": "Ausgabe",
    "subs.f_sign_in": "Einnahme",
    "subs.f_category": "Kategorie",
    "subs.f_payment": "Zahlart",
    "subs.f_note": "Notiz",
    "subs.f_rhythm": "Rhythmus",
    "subs.f_every": "alle",
    "subs.f_unit_week": "Wochen",
    "subs.f_unit_month": "Monate",
    "subs.f_unit_year": "Jahre",
    "subs.f_anchor_day": "am Tag",
    "subs.f_anchor_day_hint": (
        "leer = Tag des Beginns. Der 31. rutscht in kurzen Monaten auf den letzten."
    ),
    "subs.f_anchor_month": "im Monat",
    "subs.f_starts_on": "Beginn",
    "subs.f_active": "läuft",
    "subs.f_share": "Anteil",
    "subs.f_share_none": "nicht teilen",
    "subs.f_share_id": "Benutzer-ID",
    "subs.f_share_hint": "Gilt ab der nächsten Fälligkeit. Bereits erzeugte Anteile bleiben.",
    "subs.f_icon": "Icon",
    "subs.f_icon_domain": "Domain des Dienstes",
    "subs.f_icon_domain_hint": (
        "Wird einmalig beim Dienst selbst geholt und liegt danach hier. Kein "
        "Umweg über einen Favicon-Dienst — der erführe sonst, welche Abos hier "
        "laufen. Klappt es nicht, bleibt die Buchstabenkachel."
    ),
    "subs.f_icon_fetch": "holen",
    "subs.f_icon_upload": "eigenes Bild",
    "subs.f_icon_remove": "Icon entfernen",
    "subs.f_icon_after_save": "Ein Icon lässt sich setzen, sobald das Abo gespeichert ist.",
    "subs.save": "Speichern",
    "subs.cancel": "Abbrechen",
    "subs.edit": "ändern",
    "subs.end": "beenden",
    "subs.delete_title": "Abo löschen (Buchungen bleiben)",
    # --- Rückwirkend beenden ---
    "subs.end_title": "Abo beenden",
    "subs.end_hint": (
        "Letzte Fälligkeit, die noch zählt. Liegt sie in der Vergangenheit, "
        "werden die Buchungen danach wieder entfernt."
    ),
    "subs.end_last": "Letzte Fälligkeit",
    "subs.end_confirm": "Beenden",
    # -------------------------------------------------------- Teilen-Dialog
    "share.title": "Buchung teilen",
    "share.public_id_label": "Benutzer-ID der anderen Person",
    "share.recent": "Zuletzt:",
    "share.mode_even": "50/50",
    "share.mode_full": "Voll erstatten",
    "share.mode_reverse": "Ich schulde",
    "share.items_legend": "Welche Elemente? (nichts anfassen = alles)",
    "share.items_all": "alle",
    "share.items_none": "keins",
    "share.note_optional": "(freiwillig)",
    "share.submit": "Teilen",
    # -------------------------------------------------------- Einstellungen
    "settings.title": "Einstellungen",
    "settings.signed_in_as": "angemeldet als",
    "settings.public_id": "Benutzer-ID",
    "settings.public_id_hint": (
        "Das ist deine Kennung zum Teilen. Gib sie weiter, wenn jemand eine Buchung "
        "mit dir teilen soll — es gibt bewusst keine Benutzerliste, in der man sich "
        "gegenseitig findet."
    ),
    "settings.token": "API-Token",
    "settings.token_hint_html": (
        "Für Zugriffe ohne Browser — iPhone-Shortcuts, <code>curl</code>, Skripte. "
        "Als Header mitschicken: <code>Authorization: Bearer &lt;token&gt;</code>. "
        "Im Browser brauchst du ihn nicht; dort zählt deine Anmeldung."
    ),
    "settings.reveal": "Anzeigen",
    "settings.hide": "Verbergen",
    "settings.token_created": "Erzeugt am {date}.",
    "settings.rotate_summary": "Token erneuern",
    "settings.rotate_hint_html": (
        "Der alte Token gilt danach <strong>sofort</strong> nicht mehr. Jeder "
        "eingerichtete Shortcut muss neu befüllt werden. Deine Anmeldung im Browser "
        "bleibt bestehen — das sind zwei verschiedene Dinge."
    ),
    "settings.rotate_button": "Token jetzt erneuern",
    "settings.password": "Passwort",
    "settings.no_password_html": (
        "Für dieses Konto ist noch kein Passwort gesetzt. Anmelden geht erst nach "
        "<code>python -m app.users passwd {handle}</code>."
    ),
    "settings.password_current": "Aktuelles Passwort",
    "settings.password_new": "Neues Passwort",
    "settings.password_min": "(mindestens 8 Zeichen)",
    "settings.password_submit": "Passwort ändern",
    "settings.language": "Sprache",
    "settings.language_hint": (
        "Gilt für deine Oberfläche und für die Meldungen der API. Kategorien und "
        "Warengruppen bleiben stehen, wie sie eingetragen wurden — sie sind Daten "
        "und gehören allen Benutzern gemeinsam, nicht der Beschriftung."
    ),
    "settings.language_submit": "Sprache übernehmen",
    "settings.timezone": "Zeitzone",
    "settings.timezone_hint": (
        "Gilt für die Anzeige **und** für die Monatsgrenzen der Auswertung: eine "
        "Buchung vom 1. März 00:30 Ortszeit gehört in den März. Gespeichert wird "
        "weiterhin ausschließlich UTC — die Umstellung ändert keine Daten, nur "
        "ihre Einordnung."
    ),
    "settings.timezone_submit": "Zeitzone übernehmen",
    "settings.theme": "Farbe",
    "settings.theme_hint": (
        "Vier Farbwelten. Ob die helle oder die dunkle Fassung greift, "
        "entscheidet weiterhin dein Betriebssystem — die Farbe wählt den Ton, "
        "nicht die Helligkeit."
    ),
    "settings.theme_submit": "Farbe übernehmen",
    "theme.nachtblau": "Nachtblau",
    "theme.graphit": "Graphit",
    "theme.moos": "Moos",
    "theme.pflaume": "Pflaume",
    "settings.devices": "Angemeldete Geräte",
    "settings.device": "Gerät",
    "settings.last_seen": "Zuletzt gesehen",
    "settings.expires": "Läuft ab",
    "settings.device_unknown": "Unbekannt",
    "settings.this_session": "diese Sitzung",
    "settings.logout": "Abmelden",
    "settings.logout_all": "Auf allen anderen Geräten abmelden",
    # ------------------------------------------------------------ Auswertung
    "report.title": "Auswertung",
    "report.h1": "Auswertung · {label}",
    "report.period_month": "Monat",
    "report.period_year": "Jahr",
    "report.context.one": "{label} · {count} Buchung",
    "report.context.other": "{label} · {count} Buchungen",
    "report.context_empty": "{label} · nichts erfasst",
    "report.prev_period": "Zeitraum davor",
    "report.next_period": "Zeitraum danach",
    "report.saldo_period": "Saldo {period}",
    "report.vs_prev_month": "gegenüber dem Vormonat",
    "report.vs_prev_year": "gegenüber dem Vorjahr",
    "report.income": "Einnahmen",
    "report.expenses": "Ausgaben",
    "report.avg_per_day": "Ø pro Tag",
    "report.over_days.one": "über {count} Tag",
    "report.over_days.other": "über {count} Tage",
    "report.other_currencies": "Ausgewertet wird nur {currency}. Nicht enthalten:",
    "report.other_currencies_tail": (
        "Beträge verschiedener Währungen zu addieren ergäbe eine Zahl ohne Bedeutung."
    ),
    "report.ring_title": "Wohin das Geld geht",
    "report.ring_sub": (
        "Kategorie der ganzen Buchung, nicht Warengruppe der einzelnen Position. "
        "Ein Klick öffnet die Warengruppen darin."
    ),
    "report.ring_aria": (
        "Ausgaben nach Kategorie, {label}. Die Werte stehen daneben in der Legende."
    ),
    "report.total_saldo": "Saldo gesamt",
    "report.ring_note_html": (
        "<strong>Saldo gesamt</strong> ist die Summe aller erfassten Buchungen{since} "
        "— kein Kontostand. Die App kennt nur, was hier eingetragen wurde."
    ),
    "report.ring_note_since": " seit dem {date}",
    "report.twelve_months": "Zwölf Monate",
    "report.twelve_months_sub": "Ein Klick auf einen Monat wertet ihn aus.",
    "report.bars_aria": (
        "Einnahmen und Ausgaben der letzten zwölf Monate. Die Werte stehen unten "
        "in der Tabelle."
    ),
    "report.bar_title": "{label}: Ausgaben {expense}, Einnahmen {income}",
    "report.peak": "Höchster Balken: {amount}",
    "report.top_merchants": "Top-Händler",
    "report.top_groups": "Top-Warengruppen",
    "report.top_groups_sub": "Aus den Positionen — nur Buchungen mit Elementen.",
    "report.table_toggle": "Zahlen als Tabelle",
    "report.table_categories": "Ausgaben nach Kategorie · {label}",
    "report.share": "Anteil",
    "report.sum": "Summe",
    "report.curve_table": "Saldoverlauf · {label}",
    "report.day": "Tag",
    "report.month": "Monat",
    "report.change": "Veränderung",
    "report.saldo": "Saldo",
    "report.days_plural": "Tage",
    "report.months_plural": "Monate",
    "report.curve_hint_html": (
        "Kumuliert über <strong>alle</strong> erfassten Buchungen, nicht nur über "
        "{label} — „Stand davor“ ist der Saldo am Ende des Zeitraums davor. {unit} "
        "ohne Buchung sind ausgelassen; dort ändert sich der Saldo nicht."
    ),
    "report.empty": "Für {label} gibt es nichts zu zeigen —",
    "report.empty_link": "jetzt etwas erfassen",
    "report.drilldown_share": "{share} der Ausgaben",
    "report.drilldown_hint": (
        "„{no_items}“ sind Buchungen ohne Positionen, „{no_group}“ sind Positionen, "
        "die im Wörterbuch noch nichts sind."
    ),
    "report.dialog_label": "Warengruppen der Kategorie",
    "report.footer": (
        "Monatsgrenzen in {tz} · Beträge in Cent gespeichert · „Saldo gesamt“ ist "
        "die Summe aller erfassten Buchungen, kein Kontostand"
    ),
    # Beschriftungen aus app/services/reporting.py.
    "report.no_category": "ohne Kategorie",
    "report.no_group": "ohne Warengruppe",
    "report.no_items": "ohne Elemente",
    "report.unassigned": "nicht zugeordnet",
    # Heißt nicht "report.other": ein Schlüssel auf ".other" liest sich wie die
    # Mehrzahlform eines gebeugten Paares, und tests/test_i18n.py prüft genau
    # das — ein ".other" ohne ".one" wäre sonst nicht von einem Fehler zu
    # unterscheiden.
    "report.other_bucket": "Sonstiges",
    "report.no_merchant": "ohne Händler",
    "report.today": "Heute",
    "report.before_short": "davor",
    "report.before_long": "Stand davor",
    # Die Beschriftung einer Periode. Als Vorlage und nicht als f-String im
    # Service, weil das Spanische ein „de" dazwischen setzt: „agosto de 2026".
    "report.month_label": "{month} {year}",
    "report.year_label": "Jahr {year}",
    # Monatsnamen. Eigene Schlüssel statt strftime: %B zieht die Namen aus der
    # LC_TIME des Prozesses, und die steht im Container auf "C".
    "month.1": "Januar",
    "month.2": "Februar",
    "month.3": "März",
    "month.4": "April",
    "month.5": "Mai",
    "month.6": "Juni",
    "month.7": "Juli",
    "month.8": "August",
    "month.9": "September",
    "month.10": "Oktober",
    "month.11": "November",
    "month.12": "Dezember",
    "month.abbr.1": "Jan",
    "month.abbr.2": "Feb",
    "month.abbr.3": "Mär",
    "month.abbr.4": "Apr",
    "month.abbr.5": "Mai",
    "month.abbr.6": "Jun",
    "month.abbr.7": "Jul",
    "month.abbr.8": "Aug",
    "month.abbr.9": "Sep",
    "month.abbr.10": "Okt",
    "month.abbr.11": "Nov",
    "month.abbr.12": "Dez",
    # -------------------------------------------------------- Fehler der API
    "error.not_authenticated": "Nicht angemeldet — Bearer-Token oder gültige Sitzung nötig",
    "error.login_failed": "Anmeldename oder Passwort falsch",
    "error.current_password_wrong": "Aktuelles Passwort falsch",
    "error.file_required": "Mindestens eine Datei im Feld 'file' erforderlich",
    "error.receipt_not_found": "Beleg nicht gefunden",
    "error.image_purged": "Bild wurde bereits von der Platte geräumt",
    "error.image_missing": "Bilddatei fehlt auf der Platte",
    "error.transaction_not_found": "Buchung nicht gefunden",
    "error.no_such_user": "Zu dieser Benutzer-ID gibt es niemanden",
    "error.share_not_found": "Anteil nicht gefunden",
    "error.only_owner_may_revoke": (
        "Nur wer die Buchung erfasst hat, kann die Teilung zurücknehmen"
    ),
    "error.sum_mismatch": (
        "Positionen ergeben {actual} Cent, der Beleg lautet über {expected} Cent "
        "(Differenz {difference})"
    ),
    "error.share_self": "Mit sich selbst teilen geht nicht",
    "error.share_zero": "Ein Anteil über 0 Cent ist keine Abmachung",
    "error.share_mode": "Unbekannter Modus {mode}",
    "error.share_mode_allowed": "Unbekannter Modus {mode}, erlaubt sind {allowed}",
    "error.share_no_items": "Ohne ein Element gibt es nichts zu teilen",
    "error.share_item_unknown": "Ein gewähltes Element gehört nicht zu dieser Buchung",
    "error.share_duplicate": "Diese Buchung ist mit dieser Person bereits geteilt",
    "error.edit_settled_share": (
        "An dieser Buchung hängt ein ausgeglichener Anteil — es ist Geld "
        "geflossen, und damit steht sie fest"
    ),
    "error.edit_amount_open_share": (
        "Betrag und Währung stehen fest, solange ein Anteil daran hängt. "
        "Teilung zurücknehmen, korrigieren, neu teilen"
    ),
    "error.edit_amount_line_items": (
        "Betrag und Währung stehen fest, solange Elemente daran hängen — sonst "
        "ginge die Summe der Elemente nicht mehr auf"
    ),
    "error.delete_subscription": (
        "Eine Abo-Buchung käme beim nächsten Seitenaufruf wieder, weil offene "
        "Fälligkeiten abgeleitet werden. Setze am Abo ein Enddatum"
    ),
    "error.classifier_unavailable": (
        "Kein ANTHROPIC_API_KEY gesetzt — die Klassifizierung ist abgeschaltet."
    ),
    "error.llm_unreachable": "Sprachmodell nicht erreichbar: {detail}",
    "error.alias_empty": "Bezeichnung {name} ergibt normalisiert keinen Schlüssel",
    "error.unknown_language": "Unbekannte Sprache {language}",
    "error.unknown_timezone": "Unbekannte Zeitzone {timezone}",
    "error.unknown_theme": "Unbekannte Farbe {theme}",
    "error.subscription_not_found": "Abo nicht gefunden",
    "error.subscription_end_before_start": "Das Ende darf nicht vor dem Beginn liegen",
    "error.subscription_interval": "Unbekannter Rhythmus {unit}, erlaubt sind {allowed}",
    "error.icon_domain_invalid": "{domain} sieht nicht nach einer Domain aus",
    "error.icon_domain_blocked": "{domain} zeigt nicht ins offene Netz",
    "error.icon_not_found": "Bei {domain} war kein brauchbares Icon zu finden",
    "error.icon_not_an_image": "Das ist kein PNG, JPEG, GIF oder ICO",
    "error.icon_too_large": "Bild ist größer als {limit} KB",
    "error.icon_missing": "Zu diesem Abo gibt es kein Icon",
    # ----------------------------------------------------------- Texte in JS
    # Alles unter "js." landet über catalog_for() als JSON im Markup. Der
    # Präfix ist die Grenze: was hier nicht steht, geht auch nicht an den
    # Browser, und niemand muss raten, welcher Text wo gebraucht wird.
    "js.session_expired": "Sitzung abgelaufen — bitte neu anmelden.",
    "js.session_expired_redirect": "Sitzung abgelaufen — weiter zur Anmeldung.",
    "js.error": "Fehler {status}: {detail}",
    "js.network_error": "Netzwerkfehler: {message}",
    # Das Beispiel steht ausgeschrieben im Satz und nicht als Platzhalter: es
    # ist in jeder Sprache ein anderes (19,99 gegen 19.99), und ein Platzhalter
    # brächte nur eine zweite Stelle, an der dieselbe Schreibweise hängt.
    "js.amount_unreadable": "Betrag nicht lesbar — z. B. 19,99",
    "js.amount_too_large": "Betrag ist unrealistisch groß",
    "js.login_failed": "Anmeldename oder Passwort falsch.",
    "js.amount_zero": "Betrag ist 0.",
    "js.saved": "{amount} bei {merchant} gespeichert{again}.",
    "js.again_existing": " (war schon angelegt)",
    "js.no_file": "Keine Datei gewählt.",
    "js.uploading.one": "Lade {count} Datei hoch…",
    "js.uploading.other": "Lade {count} Dateien hoch…",
    "js.upload_fresh": "{count} gespeichert",
    "js.upload_known": "{count} schon bekannt",
    "js.upload_done": "{parts}. OCR läuft im Hintergrund.",
    "js.settle_failed": "Konnte nicht als beglichen markiert werden",
    "js.unsettle_failed": "Konnte nicht zurückgesetzt werden",
    "js.delete_failed": "Konnte nicht entfernt werden",
    "js.revoke_confirm": "Teilung zurücknehmen? Der Posten verschwindet bei beiden.",
    "js.share_other_person": "die andere Person",
    "js.share_owes_you": "{who} schuldet dir dann {amount}.",
    "js.share_you_owe": "Du schuldest {who} dann {amount}.",
    "js.subs_save_failed": "Abo konnte nicht gespeichert werden",
    "js.subs_delete_confirm": (
        "Abo löschen? Die bereits erzeugten Buchungen bleiben stehen — wer die "
        "loswerden will, beendet das Abo stattdessen zu einem Datum."
    ),
    "js.subs_icon_failed": "Icon konnte nicht gesetzt werden",
    "js.subs_end_failed": "Abo konnte nicht beendet werden",
    "js.subs_backfill.one": "Legt rückwirkend 1 Buchung an ({amount}).",
    "js.subs_backfill.other": "Legt rückwirkend {count} Buchungen an ({amount}).",
    "js.subs_backfill_none": "Legt vorerst keine Buchung an.",
    "js.subs_end_removes.one": "1 Buchung wird entfernt ({amount}).",
    "js.subs_end_removes.other": "{count} Buchungen werden entfernt ({amount}).",
    "js.subs_end_removes_none": "Es wird keine Buchung entfernt.",
    "js.subs_end_keep": "stehenlassen",
    "js.subs_end_blocked": "Bleibt stehen, egal was:",
    "js.subs_blocked_settled_share": "ausgeglichener Anteil — es ist Geld geflossen",
    "js.subs_blocked_attachment": "ein Beleg hängt daran",
    "js.share_needs_items": "Bitte mindestens ein Element auswählen.",
    "js.share_needs_id": "Bitte die Benutzer-ID der anderen Person eintragen.",
    "js.edit_saved": "Gespeichert.",
    "js.edit_failed": "Konnte nicht gespeichert werden",
    "js.edit_nothing": "Nichts geändert.",
    "js.edit_needs_merchant": "Händler und Zahlart dürfen nicht leer sein.",
    # Warum ein Feld gesperrt ist. Steht am Feld und nicht in einer
    # Fehlermeldung nach dem Klick: gesperrt und unerklärt sieht nach einem
    # Fehler aus.
    "js.edit_locked_settled": (
        "Diese Buchung ist ausgeglichen geteilt — es ist Geld geflossen, "
        "und damit steht sie fest."
    ),
    "js.edit_amount_locked_share": (
        "Betrag und Währung stehen fest, solange ein Anteil daran hängt: der "
        "Anteil ist als Zahl gespeichert und würde nicht mitwandern. Teilung "
        "zurücknehmen, korrigieren, neu teilen."
    ),
    "js.edit_amount_locked_items": (
        "Betrag und Währung stehen fest, solange Elemente daran hängen — "
        "sonst ginge die Summe der Elemente nicht mehr auf."
    ),
    # Löschvorschau. Der erste Satz nennt immer den Betrag; was darunter steht,
    # hängt daran und wird nur aufgezählt, wenn es das gibt.
    "js.del_intro": "{amount} löschen. Das entfernt außerdem:",
    "js.del_only_row": "{amount} löschen. Es hängt nichts weiter daran.",
    "js.del_items.one": "1 Element",
    "js.del_items.other": "{count} Elemente",
    "js.del_shares": "den geteilten Posten bei {names} — dort verschwindet die Zeile",
    "js.del_receipts.one": "1 Beleg kehrt als ungebucht nach /pruefen zurück",
    "js.del_receipts.other": "{count} Belege kehren als ungebucht nach /pruefen zurück",
    "js.del_receipts_purged.one": "davon 1 ohne Bild — das war schon weggeräumt",
    "js.del_receipts_purged.other": "davon {count} ohne Bild — die waren schon weggeräumt",
    "js.del_blocked_settled_share": (
        "Nicht löschbar: ein Anteil ist ausgeglichen, es ist Geld geflossen."
    ),
    "js.del_blocked_subscription": (
        "Nicht löschbar: das ist eine Abo-Buchung. Sie käme beim nächsten "
        "Seitenaufruf wieder — setze stattdessen am Abo ein Enddatum."
    ),
    "js.del_preview_failed": "Vorschau konnte nicht geladen werden",
    "js.del_failed": "Konnte nicht gelöscht werden",
    "js.transaction": "Buchung",
    "js.copied": "{label} kopiert.",
    "js.copy_failed": "{label} konnte nicht kopiert werden — bitte markieren.",
    "js.public_id": "Benutzer-ID",
    "js.token": "Token",
    "js.rotate_confirm": "Neuen Token erzeugen? Der alte gilt sofort nicht mehr.",
    "js.token_rotated": "Neuer Token erzeugt — jetzt in die Shortcuts übertragen.",
    "js.password_changed": "Passwort geändert.",
    "js.logout_all_confirm": "Alle anderen Geräte abmelden?",
    "js.language_saved": "Sprache geändert.",
    "js.timezone_saved": "Zeitzone geändert.",
    "js.image_not_loadable": "Bild nicht ladbar: {message}",
    "js.name_unsure_title": (
        "Diese Bezeichnung hat die Erkennung unsicher gelesen — bitte gegen den Bon "
        "prüfen, bevor sie ins Wörterbuch wandert."
    ),
    "js.remove_row": "Zeile entfernen",
    "js.no_items": "keine Elemente",
    "js.sums_up": "geht auf",
    "js.difference": "Differenz {amount}",
    "js.draft_saved": "Zwischenstand in diesem Browser gesichert ({time}).",
    "js.rest_item": "Restbetrag",
    "js.total_missing": "Belegsumme fehlt oder ist unlesbar.",
    "js.total_zero": "Belegsumme ist 0.",
    "js.item_no_total": "Element {index} ({name}) hat keine lesbare Summe.",
    "js.items_mismatch": (
        "Elemente ergeben {items}, der Beleg lautet über {receipt}. Differenz {difference}."
    ),
    "js.booked": "{amount} gebucht{again}.{learned} Weiter zur Warteschlange…",
    "js.again_booked": " (war schon gebucht)",
    "js.learned.one": " {count} Wörterbucheintrag gespeichert.",
    "js.learned.other": " {count} Wörterbucheinträge gespeichert.",
    "js.proposal_not_loadable": "Vorschlag nicht ladbar: {message}",
    "js.no_lines": "Im Belegbild wurden keine Elemente erkannt — bitte von Hand erfassen.",
    "js.no_ocr": "Für diesen Beleg liegt kein OCR-Ergebnis vor (Status {status}).",
    "js.lines_taken.one": "{count} Element aus dem Belegbild übernommen",
    "js.lines_taken.other": "{count} Elemente aus dem Belegbild übernommen",
    "js.merchant_taken": "Händler „{merchant}“",
    "js.names_unsure.one": "{count} Bezeichnung unsicher gelesen — rot markiert",
    "js.names_unsure.other": "{count} Bezeichnungen unsicher gelesen — rot markiert",
    "js.total_not_confident": (
        "die erkannte Belegsumme geht nicht auf — bitte Summe und Zeilen prüfen"
    ),
    "js.nothing_to_classify": "Kein Element ohne Warengruppe — nichts einzusortieren.",
    "js.classifying": "{count} Bezeichnungen werden eingeordnet…",
    "js.classified": "{classified} von {requested} eingeordnet",
    "js.classified_skipped": ", {count} standen schon im Wörterbuch",
    "js.classified_undecided": ", {count} offen geblieben",
    "js.classified_tail": (
        ". Vorschläge stehen als Chip unter der Bezeichnung — Klick übernimmt sie."
    ),
    "js.classify_failed": "Einsortieren fehlgeschlagen: {message}",
}
