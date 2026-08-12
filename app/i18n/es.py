"""Catálogo en español.

Traducido de ``de.py``, que sigue siendo la referencia. Decisiones de
terminología que se mantienen en toda la aplicación, igual de estrictamente que
en el original alemán:

* ``Buchung`` → **movimiento** (un apunte contable, nunca «reserva»)
* ``Beleg`` → **recibo**
* ``Element`` → **elemento** — la palabra de la interfaz para lo que el código
  llama *line item*. Ni el alemán ni el español dicen «artículo»: una línea del
  recibo es igual de a menudo un envase, un cupón o un descuento.
* ``Kategorie`` → **categoría** (el movimiento entero), ``Warengruppe`` →
  **grupo de productos** (una sola línea del recibo). Dos niveles, dos
  palabras, nunca mezcladas — véase CLAUDE.md.
* ``Wörterbuch`` → **diccionario**, ``Saldo`` → **saldo**.

El original se dirige al lector de tú; el español hace lo mismo.
"""

from __future__ import annotations

MESSAGES: dict[str, str] = {
    # -------------------------------------------------------------- Estructura
    "app.title": "Finanzas",
    "nav.report": "Resumen",
    "nav.transactions": "Movimientos",
    "nav.shared": "Compartido",
    "nav.new": "Añadir",
    "nav.review": "Revisar",
    "nav.subscriptions": "Suscripciones",
    "nav.settings": "Ajustes",
    # --------------------------------------------------------------- Recurrente
    "common.close": "Cerrar",
    "common.cancel": "Cancelar",
    "common.copy": "Copiar",
    "common.date": "Fecha",
    "common.amount": "Importe",
    "common.merchant": "Comercio",
    "common.category": "Categoría",
    "common.group": "Grupo de productos",
    "common.payment_method": "Forma de pago",
    "common.source": "Origen",
    # Formas de pago: los únicos *valores* de la base de datos que se traducen.
    # Vienen de una lista cerrada del formulario, no de un teclado; véase
    # app/services/payment_methods.py. «girocard» es un nombre de producto.
    "payment.girocard": "girocard",
    "payment.cash": "Efectivo",
    "payment.credit_card": "Tarjeta de crédito",
    "payment.paypal": "PayPal",
    "payment.transfer": "Transferencia",
    "payment.direct_debit": "Domiciliación",
    "common.qty": "Cantidad",
    "common.unit": "Unitario",
    "common.total": "Total",
    "common.note": "Nota",
    "common.optional": "opcional",
    "common.expense": "Gasto",
    "common.income": "Ingreso",
    "common.refund": "Reembolso",
    "common.sign_group": "Signo",
    "common.receipt_name": "Nombre en el recibo",
    "common.receipt_total": "Total del recibo",
    "common.footer_tz": "Horas en {tz}",
    "common.footer_cents": "Importes guardados en céntimos",
    # Los tres de abajo son iguales en todos los idiomas a propósito: muestran
    # *datos* — un grupo de productos, una categoría, una línea de recibo — y
    # esos datos viven como texto libre en una tabla que comparten todos los
    # usuarios. Un ejemplo traducido invitaría a crear el mismo cajón otra vez
    # con otro nombre.
    "example.amount": "19,99",
    "example.receipt_total": "78,40",
    "example.merchant": "Rewe",
    "example.public_id": "p. ej. K7M2Q",
    "example.raw_name": "BADEJUNGE SCH.",
    "example.group": "Käse",
    "example.category": "Lebensmittel",
    # ---------------------------------------------------------------- Acceso
    "login.title": "Iniciar sesión",
    "login.subtitle": "Finanzas · accesible solo dentro de la tailnet",
    "login.account": "Cuenta",
    "login.handle": "Usuario",
    "login.password": "Contraseña",
    "login.submit": "Iniciar sesión",
    "login.no_account": (
        "¿Sin cuenta? Las cuentas las crea quien administra el servidor, "
        "desde la línea de comandos:"
    ),
    # ----------------------------------------------------------- Movimientos
    "transactions.title": "Últimos movimientos",
    "transactions.subtitle": (
        "Las {count} entradas más recientes, ordenadas por fecha del movimiento. "
        "Las filas con elementos se pueden pulsar."
    ),
    "transactions.subtitle_empty": "Todavía no hay nada registrado.",
    "transactions.show_items": "Ver los elementos",
    "transactions.shared": "compartido",
    "transactions.shared_title": "Ya compartido",
    "transactions.share": "compartir",
    "transactions.booking": "Movimiento",
    "transactions.dialog_label": "Elementos del movimiento",
    "transactions.source_shared": "compartido",
    "transactions.from_person": "de {name}",
    "transactions.of_amount": "de {amount}",
    "transactions.my_part": "Mi parte",
    "transactions.shared_with": "Compartido con {name}: {amount}",
    "transactions.empty": "Todavía no hay nada —",
    "transactions.empty_link": "añade algo ahora",
    "transactions.edit": "editar",
    "items.count.one": "{count} elemento",
    "items.count.other": "{count} elementos",
    # ------------------------------------------------------- Editar un apunte
    "edit.title": "Editar movimiento",
    "edit.submit": "Guardar",
    "edit.amount_label": "Importe",
    "edit.amount_hint": "Sin signo — gasto o ingreso se elige al lado.",
    "edit.delete_legend": "Borrar movimiento",
    "edit.delete_start": "Borrar …",
    "edit.delete_confirm": "Borrar definitivamente",
    "edit.delete_cancel": "Mejor no",
    # --------------------------------------------------------------- Revisar
    "review.title": "Revisar",
    "review.subtitle.one": (
        "{count} recibo sin movimiento. Lo que el OCR leyó con dudas está arriba."
    ),
    "review.subtitle.other": (
        "{count} recibos sin movimiento. Lo que el OCR leyó con dudas está arriba."
    ),
    "review.nothing_open": "Nada pendiente — todos los recibos subidos están registrados.",
    "review.uploaded": "Subido",
    "review.receipt": "Recibo",
    "review.status": "Estado",
    "review.image": "Imagen",
    "review.image_present": "disponible",
    "review.image_purged": "borrada",
    "review.empty": "Nada que revisar —",
    "review.empty_link": "sube un recibo",
    "review.footer": "Un recibo sale de esta lista en cuanto queda registrado",
    # ------------------------------------------------------- Revisar un recibo
    "review_detail.title": "Revisar recibo",
    "review_detail.uploaded_at": "subido el {datetime}",
    "review_detail.already_booked": (
        "Este recibo ya está registrado: {amount} en {merchant}, {datetime}."
    ),
    "review_detail.to_overview": "Ir a la lista",
    "review_detail.image_alt": "Imagen del recibo",
    "review_detail.image_loading": "Cargando la imagen…",
    "review_detail.total_label": "Total del recibo en euros",
    "review_detail.total_hint": "El TOTAL impreso, sin signo.",
    "review_detail.booked_at": "Hora según el recibo",
    "review_detail.booked_at_hint": "Hora local de tu cuenta, se guarda en UTC.",
    "review_detail.category_hint_html": (
        "Vale para el recibo <em>entero</em> y aparece después en la lista de "
        "movimientos. Lo que es cada línea del recibo es su grupo de productos — la "
        "columna de abajo. Se propone a partir del comercio mientras el campo esté vacío."
    ),
    "review_detail.legend_items": "Elementos",
    "review_detail.unit_currency": "Unitario €",
    "review_detail.total_currency": "Total €",
    "review_detail.credit_short": "Ab",
    "review_detail.credit_title": "Abono: devolución de envases, descuento, cupón",
    "review_detail.learn_short": "Dic",
    "review_detail.learn_title": "Guardar esta asignación en el diccionario",
    "review_detail.add_row": "Añadir elemento",
    "review_detail.add_rest": "El resto como elemento propio",
    "review_detail.reload_ocr": "Recargar la propuesta",
    "review_detail.reload_ocr_title": (
        "Descarta la tabla y vuelve a tomar la propuesta de la imagen del recibo"
    ),
    "review_detail.classify": "Clasificar los desconocidos",
    "review_detail.classify_title": (
        "Envía al modelo de lenguaje los nombres que no tienen grupo de productos. "
        "Lo que vuelve son propuestas, no grupos asignados."
    ),
    "review_detail.sum_items": "Elementos:",
    "review_detail.sum_receipt": "Recibo:",
    "review_detail.items_hint": (
        "Los elementos son opcionales — sin ellos solo se registra el total del "
        "recibo. Si los indicas, tienen que cuadrar exactamente; así un elemento "
        "olvidado se nota aquí y no meses después en un resumen."
    ),
    "review_detail.submit": "Registrar el recibo",
    # ---------------------------------------------------------------- Añadir
    "new.title": "Añadir",
    "new.subtitle": "Registra un movimiento o sube la imagen de un recibo.",
    "new.legend_transaction": "Movimiento",
    "new.amount_label": "Importe en euros",
    "new.booked_at": "Momento",
    "new.booked_at_hint": (
        "Déjalo vacío para ahora mismo. Lo que escribas es hora local de tu cuenta y se "
        "convierte a UTC."
    ),
    "new.submit": "Registrar el movimiento",
    "new.legend_receipt": "Recibo",
    "new.files": "Imagen o imágenes",
    "new.upload": "Subir",
    "new.dedupe_hint": (
        "Se deduplica por el sha256 del contenido — subir dos veces la misma imagen "
        "no crea nada nuevo."
    ),
    # ------------------------------------------------------------ Compartido
    "shared.title": "Compartido",
    "shared.subtitle": (
        "Quién debe qué a quién. Los movimientos compartidos siguen contando en el "
        "resumen de quien los registró — aquí solo está la cuenta pendiente al lado."
    ),
    "shared.owes_you": "{name} te debe",
    "shared.you_owe": "Debes a {name}",
    "shared.settled_up": "{name} — sin deudas",
    "shared.open_count.one": "1 apunte pendiente",
    "shared.open_count.other": "{count} apuntes pendientes",
    "shared.open": "Pendiente",
    "shared.with_whom": "Con quién",
    "shared.transaction": "Movimiento",
    "shared.split": "Reparto",
    "shared.mode_even": "50/50",
    "shared.mode_full": "entero",
    "shared.item_subset": "{count} de {total} elementos",
    "shared.mode_reverse": "asumido",
    "shared.settle": "saldado",
    "shared.revoke_title": "Deshacer el reparto",
    "shared.none_open": "Nada pendiente. Los movimientos se comparten desde la",
    "shared.none_open_link": "lista de movimientos",
    "shared.already_settled": "Ya saldado ({count})",
    "shared.unsettle": "deshacer",
    # --- Suscripciones ----------------------------------------------------
    # Los ejemplos en los marcadores (Netflix) son idénticos en todos los
    # idiomas — son datos, no interfaz.
    "subs.title": "Suscripciones",
    "subs.subtitle": (
        "Movimientos recurrentes. Aparecen solos en cuanto vencen — la próxima "
        "vez que abras esta página."
    ),
    "subs.monthly_total": "Gastos fijos al mes",
    "subs.monthly_income": "Ingresos recurrentes",
    "subs.count.one": "1 suscripción",
    "subs.count.other": "{count} suscripciones",
    "subs.add": "Añadir suscripción",
    "subs.none": "Aún no hay suscripciones.",
    "subs.next_due": "próxima el {date}",
    "subs.no_next_due": "no vence nada más",
    "subs.open_count.one": "1 vencimiento sin registrar",
    "subs.open_count.other": "{count} vencimientos sin registrar",
    "subs.paused": "en pausa",
    "subs.ended": "termina el {date}",
    "subs.shared_with": "compartida con {name}",
    "subs.rhythm_week.one": "semanal",
    "subs.rhythm_week.other": "cada {count} semanas",
    "subs.rhythm_month.one": "mensual",
    "subs.rhythm_month.other": "cada {count} meses",
    "subs.rhythm_year.one": "anual",
    "subs.rhythm_year.other": "cada {count} años",
    # --- Formulario ---
    "subs.form_new": "Nueva suscripción",
    "subs.form_edit": "Editar suscripción",
    "subs.f_name": "Nombre",
    "subs.f_name_hint": "p. ej. Netflix",
    "subs.f_merchant": "Comercio en el movimiento",
    "subs.f_merchant_hint": "vacío = igual que el nombre",
    "subs.f_amount": "Importe",
    "subs.f_sign_out": "Gasto",
    "subs.f_sign_in": "Ingreso",
    "subs.f_category": "Categoría",
    "subs.f_payment": "Método de pago",
    "subs.f_note": "Nota",
    "subs.f_rhythm": "Ritmo",
    "subs.f_every": "cada",
    "subs.f_unit_week": "semanas",
    "subs.f_unit_month": "meses",
    "subs.f_unit_year": "años",
    "subs.f_anchor_day": "el día",
    "subs.f_anchor_day_hint": (
        "vacío = el día del inicio. El 31 pasa al último día en meses cortos."
    ),
    "subs.f_anchor_month": "en el mes",
    "subs.f_starts_on": "Inicio",
    "subs.f_active": "activa",
    "subs.f_share": "Reparto",
    "subs.f_share_none": "no repartir",
    "subs.f_share_id": "ID de usuario",
    "subs.f_share_hint": (
        "Vale a partir del próximo vencimiento. Los repartos ya creados se mantienen."
    ),
    "subs.f_icon": "Icono",
    "subs.f_icon_domain": "Dominio del servicio",
    "subs.f_icon_domain_hint": (
        "Se descarga una sola vez del propio servicio y luego se queda aquí. "
        "Sin rodeo por un servicio de favicons — ese sabría qué suscripciones "
        "hay aquí. Si falla, se mantiene la ficha con la letra."
    ),
    "subs.f_icon_fetch": "descargar",
    "subs.f_icon_upload": "imagen propia",
    "subs.f_icon_remove": "Quitar icono",
    "subs.f_icon_after_save": "El icono se puede poner en cuanto se guarde la suscripción.",
    "subs.save": "Guardar",
    "subs.cancel": "Cancelar",
    "subs.edit": "editar",
    "subs.end": "terminar",
    "subs.delete_title": "Eliminar suscripción (los movimientos se mantienen)",
    # --- Terminar, también con efecto retroactivo ---
    "subs.end_title": "Terminar suscripción",
    "subs.end_hint": (
        "Último vencimiento que cuenta. Si está en el pasado, los movimientos "
        "posteriores se eliminan de nuevo."
    ),
    "subs.end_last": "Último vencimiento",
    "subs.end_confirm": "Terminar",
    # ------------------------------------------------------- Diálogo compartir
    "share.title": "Compartir el movimiento",
    "share.public_id_label": "ID de usuario de la otra persona",
    "share.recent": "Recientes:",
    "share.mode_even": "50/50",
    "share.mode_full": "Reembolsar entero",
    "share.mode_reverse": "Lo debo yo",
    "share.items_legend": "¿Qué elementos? (sin tocar nada se comparte todo)",
    "share.items_all": "todos",
    "share.items_none": "ninguno",
    "share.note_optional": "(opcional)",
    "share.submit": "Compartir",
    # ---------------------------------------------------------------- Ajustes
    "settings.title": "Ajustes",
    "settings.signed_in_as": "con la sesión iniciada como",
    "settings.public_id": "ID de usuario",
    "settings.public_id_hint": (
        "Este es tu identificador para compartir. Dáselo a quien quiera compartir un "
        "movimiento contigo — a propósito no hay ninguna lista de usuarios en la que "
        "encontrarse."
    ),
    "settings.token": "Token de la API",
    "settings.token_hint_html": (
        "Para accesos sin navegador — atajos del iPhone, <code>curl</code>, scripts. "
        "Se envía como cabecera: <code>Authorization: Bearer &lt;token&gt;</code>. "
        "En el navegador no te hace falta; allí vale tu sesión."
    ),
    "settings.reveal": "Mostrar",
    "settings.hide": "Ocultar",
    "settings.token_created": "Creado el {date}.",
    "settings.rotate_summary": "Renovar el token",
    "settings.rotate_hint_html": (
        "El token anterior deja de valer <strong>al instante</strong>. Cada atajo que "
        "tengas montado hay que rellenarlo de nuevo. Tu sesión en el navegador sigue "
        "abierta — son dos cosas distintas."
    ),
    "settings.rotate_button": "Renovar el token ahora",
    "settings.password": "Contraseña",
    "settings.no_password_html": (
        "Esta cuenta todavía no tiene contraseña. Solo se puede iniciar sesión después "
        "de <code>python -m app.users passwd {handle}</code>."
    ),
    "settings.password_current": "Contraseña actual",
    "settings.password_new": "Contraseña nueva",
    "settings.password_min": "(al menos 8 caracteres)",
    "settings.password_submit": "Cambiar la contraseña",
    "settings.language": "Idioma",
    "settings.language_hint": (
        "Vale para tu interfaz y para los mensajes de la API. Las categorías y los "
        "grupos de productos se quedan tal y como se escribieron — son datos, "
        "compartidos por todos los usuarios, no etiquetas."
    ),
    "settings.language_submit": "Aplicar el idioma",
    "settings.timezone": "Zona horaria",
    "settings.timezone_hint": (
        "Vale para lo que se muestra **y** para los límites de mes del informe: un "
        "gasto del 1 de marzo a las 00:30 hora local pertenece a marzo. Se sigue "
        "guardando todo en UTC — cambiarla no cambia ningún dato, solo cómo se "
        "agrupa."
    ),
    "settings.timezone_submit": "Aplicar la zona horaria",
    "settings.theme": "Color",
    "settings.theme_hint": (
        "Cuatro mundos de color. Si vale la versión clara o la oscura lo sigue "
        "decidiendo tu sistema operativo — el color elige el tono, no el brillo."
    ),
    "settings.theme_submit": "Aplicar el color",
    "theme.nachtblau": "Azul noche",
    "theme.graphit": "Grafito",
    "theme.moos": "Musgo",
    "theme.pflaume": "Ciruela",
    "settings.devices": "Dispositivos con sesión",
    "settings.device": "Dispositivo",
    "settings.last_seen": "Visto por última vez",
    "settings.expires": "Caduca",
    "settings.device_unknown": "Desconocido",
    "settings.this_session": "esta sesión",
    "settings.logout": "Cerrar sesión",
    "settings.logout_all": "Cerrar sesión en todos los demás dispositivos",
    # ---------------------------------------------------------------- Resumen
    "report.title": "Resumen",
    "report.h1": "Resumen · {label}",
    "report.period_month": "Mes",
    "report.period_year": "Año",
    "report.context.one": "{label} · {count} movimiento",
    "report.context.other": "{label} · {count} movimientos",
    "report.context_empty": "{label} · nada registrado",
    "report.prev_period": "Periodo anterior",
    "report.next_period": "Periodo siguiente",
    "report.saldo_period": "Saldo, {period}",
    "report.vs_prev_month": "frente al mes anterior",
    "report.vs_prev_year": "frente al año anterior",
    "report.income": "Ingresos",
    "report.expenses": "Gastos",
    "report.avg_per_day": "Media diaria",
    "report.over_days.one": "sobre {count} día",
    "report.over_days.other": "sobre {count} días",
    "report.other_currencies": "Solo se evalúa {currency}. No incluido:",
    "report.other_currencies_tail": (
        "Sumar importes de monedas distintas daría un número sin significado."
    ),
    "report.ring_title": "Adónde va el dinero",
    "report.ring_sub": (
        "Categoría del movimiento entero, no grupo de productos de cada elemento. "
        "Al pulsar se abren los grupos que hay dentro."
    ),
    "report.ring_aria": (
        "Gastos por categoría, {label}. Los valores están al lado, en la leyenda."
    ),
    "report.total_saldo": "Saldo total",
    "report.ring_note_html": (
        "<strong>Saldo total</strong> es la suma de todos los movimientos "
        "registrados{since} — no es el saldo de una cuenta. La aplicación solo conoce "
        "lo que se ha escrito aquí."
    ),
    "report.ring_note_since": " desde el {date}",
    "report.twelve_months": "Doce meses",
    "report.twelve_months_sub": "Al pulsar un mes se abre su resumen.",
    "report.bars_aria": (
        "Ingresos y gastos de los últimos doce meses. Los valores están abajo, en la tabla."
    ),
    "report.bar_title": "{label}: gastos {expense}, ingresos {income}",
    "report.peak": "Barra más alta: {amount}",
    "report.top_merchants": "Comercios principales",
    "report.top_groups": "Grupos de productos principales",
    "report.top_groups_sub": "De los elementos — solo movimientos que los tienen.",
    "report.table_toggle": "Los números como tabla",
    "report.table_categories": "Gastos por categoría · {label}",
    "report.share": "Porcentaje",
    "report.sum": "Total",
    "report.curve_table": "Evolución del saldo · {label}",
    "report.day": "Día",
    "report.month": "Mes",
    "report.change": "Variación",
    "report.saldo": "Saldo",
    "report.days_plural": "Los días",
    "report.months_plural": "Los meses",
    "report.curve_hint_html": (
        "Acumulado sobre <strong>todos</strong> los movimientos registrados, no solo "
        "sobre {label} — «Saldo anterior» es el saldo al final del periodo anterior. "
        "{unit} sin movimientos se omiten; allí el saldo no cambia."
    ),
    "report.empty": "Para {label} no hay nada que mostrar —",
    "report.empty_link": "añade algo ahora",
    "report.drilldown_share": "{share} de los gastos",
    "report.drilldown_hint": (
        "«{no_items}» son movimientos sin elementos, «{no_group}» son elementos que "
        "todavía no son nada en el diccionario."
    ),
    "report.dialog_label": "Grupos de productos de la categoría",
    "report.footer": (
        "Límites de mes en {tz} · importes guardados en céntimos · «Saldo total» es la "
        "suma de todos los movimientos registrados, no el saldo de una cuenta"
    ),
    "report.no_category": "sin categoría",
    "report.no_group": "sin grupo de productos",
    "report.no_items": "sin elementos",
    "report.unassigned": "sin asignar",
    "report.other_bucket": "Otros",
    "report.no_merchant": "sin comercio",
    "report.today": "Hoy",
    "report.before_short": "antes",
    "report.before_long": "Saldo anterior",
    "report.month_label": "{month} de {year}",
    "report.year_label": "Año {year}",
    "month.1": "enero",
    "month.2": "febrero",
    "month.3": "marzo",
    "month.4": "abril",
    "month.5": "mayo",
    "month.6": "junio",
    "month.7": "julio",
    "month.8": "agosto",
    "month.9": "septiembre",
    "month.10": "octubre",
    "month.11": "noviembre",
    "month.12": "diciembre",
    "month.abbr.1": "ene",
    "month.abbr.2": "feb",
    "month.abbr.3": "mar",
    "month.abbr.4": "abr",
    "month.abbr.5": "may",
    "month.abbr.6": "jun",
    "month.abbr.7": "jul",
    "month.abbr.8": "ago",
    "month.abbr.9": "sep",
    "month.abbr.10": "oct",
    "month.abbr.11": "nov",
    "month.abbr.12": "dic",
    # ------------------------------------------------------- Errores de la API
    "error.not_authenticated": (
        "Sin sesión — hace falta un token bearer o una sesión válida"
    ),
    "error.login_failed": "Usuario o contraseña incorrectos",
    "error.current_password_wrong": "La contraseña actual no es correcta",
    "error.file_required": "Hace falta al menos un archivo en el campo 'file'",
    "error.receipt_not_found": "Recibo no encontrado",
    "error.image_purged": "La imagen ya se ha borrado del disco",
    "error.image_missing": "Falta el archivo de imagen en el disco",
    "error.transaction_not_found": "Movimiento no encontrado",
    "error.no_such_user": "No hay nadie con ese ID de usuario",
    "error.share_not_found": "Reparto no encontrado",
    "error.only_owner_may_revoke": (
        "Solo quien registró el movimiento puede deshacer el reparto"
    ),
    "error.sum_mismatch": (
        "Los elementos suman {actual} céntimos y el recibo dice {expected} céntimos "
        "(diferencia {difference})"
    ),
    "error.share_self": "No se puede compartir consigo mismo",
    "error.share_zero": "Un reparto de 0 céntimos no es ningún acuerdo",
    "error.share_mode": "Modo desconocido {mode}",
    "error.share_mode_allowed": "Modo desconocido {mode}, se permiten {allowed}",
    "error.share_no_items": "Sin ningún elemento no hay nada que compartir",
    "error.share_item_unknown": "Un elemento elegido no pertenece a este movimiento",
    "error.share_duplicate": "Este movimiento ya está compartido con esta persona",
    "error.edit_settled_share": (
        "Este movimiento tiene una parte ya saldada — hubo dinero de por "
        "medio, así que queda como está"
    ),
    "error.edit_amount_open_share": (
        "El importe y la moneda no se tocan mientras haya una parte "
        "compartida. Retira lo compartido, corrige y vuelve a compartir"
    ),
    "error.edit_amount_line_items": (
        "El importe y la moneda no se tocan mientras haya elementos — si no, "
        "la suma de los elementos ya no cuadraría"
    ),
    "error.delete_subscription": (
        "Un apunte de suscripción volvería al abrir la siguiente página, "
        "porque los vencimientos se deducen. Pon una fecha de fin en la "
        "suscripción"
    ),
    "error.classifier_unavailable": (
        "No hay ANTHROPIC_API_KEY — la clasificación está desactivada."
    ),
    "error.llm_unreachable": "No se llega al modelo de lenguaje: {detail}",
    "error.alias_empty": "El nombre {name} se normaliza a una clave vacía",
    "error.unknown_language": "Idioma desconocido {language}",
    "error.unknown_timezone": "Zona horaria desconocida {timezone}",
    "error.unknown_theme": "Color desconocido {theme}",
    "error.subscription_not_found": "Suscripción no encontrada",
    "error.subscription_end_before_start": "El fin no puede ser anterior al inicio",
    "error.subscription_interval": "Ritmo desconocido {unit}, se permiten {allowed}",
    "error.icon_domain_invalid": "{domain} no parece un dominio",
    "error.icon_domain_blocked": "{domain} no apunta a la red abierta",
    "error.icon_not_found": "No se encontró ningún icono utilizable en {domain}",
    "error.icon_not_an_image": "Esto no es un PNG, JPEG, GIF ni ICO",
    "error.icon_too_large": "La imagen supera los {limit} KB",
    "error.icon_missing": "Esta suscripción no tiene icono",
    # ---------------------------------------------------------- Textos en JS
    "js.session_expired": "La sesión ha caducado — vuelve a iniciarla.",
    "js.session_expired_redirect": "La sesión ha caducado — vamos a la página de acceso.",
    "js.error": "Error {status}: {detail}",
    "js.network_error": "Error de red: {message}",
    "js.amount_unreadable": "Importe ilegible — p. ej. 19,99",
    "js.amount_too_large": "El importe es exageradamente grande",
    "js.login_failed": "Usuario o contraseña incorrectos.",
    "js.amount_zero": "El importe es 0.",
    "js.saved": "{amount} en {merchant} guardado{again}.",
    "js.again_existing": " (ya existía)",
    "js.no_file": "No has elegido ningún archivo.",
    "js.uploading.one": "Subiendo {count} archivo…",
    "js.uploading.other": "Subiendo {count} archivos…",
    "js.upload_fresh": "{count} guardados",
    "js.upload_known": "{count} ya conocidos",
    "js.upload_done": "{parts}. El OCR va por detrás.",
    "js.settle_failed": "No se ha podido marcar como saldado",
    "js.unsettle_failed": "No se ha podido deshacer",
    "js.delete_failed": "No se ha podido quitar",
    "js.revoke_confirm": "¿Deshacer el reparto? El apunte desaparece para los dos.",
    "js.share_other_person": "la otra persona",
    "js.share_owes_you": "{who} te deberá entonces {amount}.",
    "js.share_you_owe": "Deberás entonces {amount} a {who}.",
    "js.subs_save_failed": "No se pudo guardar la suscripción",
    "js.subs_delete_confirm": (
        "¿Eliminar la suscripción? Los movimientos ya creados se mantienen — "
        "para quitarlos, termina la suscripción en una fecha."
    ),
    "js.subs_icon_failed": "No se pudo poner el icono",
    "js.subs_end_failed": "No se pudo terminar la suscripción",
    "js.subs_backfill.one": "Creará 1 movimiento con efecto retroactivo ({amount}).",
    "js.subs_backfill.other": "Creará {count} movimientos con efecto retroactivo ({amount}).",
    "js.subs_backfill_none": "De momento no creará ningún movimiento.",
    "js.subs_end_removes.one": "Se eliminará 1 movimiento ({amount}).",
    "js.subs_end_removes.other": "Se eliminarán {count} movimientos ({amount}).",
    "js.subs_end_removes_none": "No se eliminará ningún movimiento.",
    "js.subs_end_keep": "mantener",
    "js.subs_end_blocked": "Se mantiene en todo caso:",
    "js.subs_blocked_settled_share": "reparto saldado — ha habido dinero de por medio",
    "js.subs_blocked_attachment": "tiene un recibo adjunto",
    "js.share_needs_items": "Elige al menos un elemento.",
    "js.share_needs_id": "Escribe el ID de usuario de la otra persona.",
    "js.edit_saved": "Guardado.",
    "js.edit_failed": "No se pudo guardar",
    "js.edit_nothing": "No has cambiado nada.",
    "js.edit_needs_merchant": "El comercio y la forma de pago no pueden estar vacíos.",
    "js.edit_locked_settled": (
        "Este movimiento tiene una parte ya saldada — hubo dinero de por "
        "medio, así que queda como está."
    ),
    "js.edit_amount_locked_share": (
        "El importe y la moneda no se tocan mientras haya una parte "
        "compartida: la parte está guardada como cifra y no se movería con "
        "ella. Retira lo compartido, corrige y vuelve a compartir."
    ),
    "js.edit_amount_locked_items": (
        "El importe y la moneda no se tocan mientras haya elementos — si no, "
        "la suma de los elementos ya no cuadraría."
    ),
    "js.del_intro": "Borrar {amount}. Esto quita además:",
    "js.del_only_row": "Borrar {amount}. No hay nada más colgando de ello.",
    "js.del_items.one": "1 elemento",
    "js.del_items.other": "{count} elementos",
    "js.del_shares": "lo compartido con {names} — allí la fila desaparece",
    "js.del_receipts.one": "1 recibo vuelve a /pruefen como no contabilizado",
    "js.del_receipts.other": "{count} recibos vuelven a /pruefen como no contabilizados",
    "js.del_receipts_purged.one": "1 de ellos sin imagen — ya estaba retirada",
    "js.del_receipts_purged.other": "{count} de ellos sin imagen — ya estaban retiradas",
    "js.del_blocked_settled_share": (
        "No se puede borrar: hay una parte saldada, hubo dinero de por medio."
    ),
    "js.del_blocked_subscription": (
        "No se puede borrar: es un apunte de suscripción. Volvería al abrir la "
        "siguiente página — pon una fecha de fin en la suscripción."
    ),
    "js.del_preview_failed": "No se pudo cargar la vista previa",
    "js.del_failed": "No se pudo borrar",
    "js.transaction": "Movimiento",
    "js.copied": "{label} copiado.",
    "js.copy_failed": "No se ha podido copiar {label} — selecciónalo a mano.",
    "js.public_id": "El ID de usuario",
    "js.token": "El token",
    "js.rotate_confirm": "¿Generar un token nuevo? El anterior deja de valer al instante.",
    "js.token_rotated": "Token nuevo generado — cópialo ahora en tus atajos.",
    "js.password_changed": "Contraseña cambiada.",
    "js.logout_all_confirm": "¿Cerrar sesión en todos los demás dispositivos?",
    "js.language_saved": "Idioma cambiado.",
    "js.timezone_saved": "Zona horaria cambiada.",
    "js.image_not_loadable": "No se puede cargar la imagen: {message}",
    "js.name_unsure_title": (
        "El reconocimiento leyó este nombre con dudas — compruébalo contra el recibo "
        "antes de que pase al diccionario."
    ),
    "js.remove_row": "Quitar la fila",
    "js.no_items": "sin elementos",
    "js.sums_up": "cuadra",
    "js.difference": "Diferencia {amount}",
    "js.draft_saved": "Borrador guardado en este navegador ({time}).",
    "js.rest_item": "Resto",
    "js.total_missing": "Falta el total del recibo o es ilegible.",
    "js.total_zero": "El total del recibo es 0.",
    "js.item_no_total": "El elemento {index} ({name}) no tiene un total legible.",
    "js.items_mismatch": (
        "Los elementos suman {items} y el recibo dice {receipt}. Diferencia {difference}."
    ),
    "js.booked": "{amount} registrado{again}.{learned} Volvemos a la cola…",
    "js.again_booked": " (ya estaba registrado)",
    "js.learned.one": " {count} entrada del diccionario guardada.",
    "js.learned.other": " {count} entradas del diccionario guardadas.",
    "js.proposal_not_loadable": "No se puede cargar la propuesta: {message}",
    "js.no_lines": (
        "No se ha reconocido ningún elemento en la imagen del recibo — escríbelos a mano."
    ),
    "js.no_ocr": "Para este recibo no hay resultado de OCR (estado {status}).",
    "js.lines_taken.one": "{count} elemento tomado de la imagen del recibo",
    "js.lines_taken.other": "{count} elementos tomados de la imagen del recibo",
    "js.merchant_taken": "comercio «{merchant}»",
    "js.names_unsure.one": "{count} nombre leído con dudas — marcado en rojo",
    "js.names_unsure.other": "{count} nombres leídos con dudas — marcados en rojo",
    "js.total_not_confident": (
        "el total reconocido del recibo no cuadra — revisa el total y las filas"
    ),
    "js.nothing_to_classify": "Ningún elemento sin grupo de productos — nada que clasificar.",
    "js.classifying": "Clasificando {count} nombres…",
    "js.classified": "{classified} de {requested} clasificados",
    "js.classified_skipped": ", {count} ya estaban en el diccionario",
    "js.classified_undecided": ", {count} se han quedado sin decidir",
    "js.classified_tail": (
        ". Las propuestas aparecen como etiqueta bajo el nombre — al pulsar se aplican."
    ),
    "js.classify_failed": "La clasificación ha fallado: {message}",
}
