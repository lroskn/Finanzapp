"""English catalogue.

Translated from ``de.py``, which stays the source of truth. A few terminology
decisions that are held consistently across the whole app, because the German
original holds them just as consistently:

* ``Buchung`` → **transaction** (never "booking": the German word is a ledger
  entry, and "booking" reads like a reservation)
* ``Beleg`` → **receipt**
* ``Element`` → **item** — the UI word for what the code calls a *line item*.
  The German UI deliberately avoids "article" because a receipt line is just as
  often a deposit, a coupon or a discount; "item" carries the same width.
* ``Kategorie`` → **category** (whole transaction), ``Warengruppe`` → **product
  group** (single receipt line). Two levels, two words, never mixed — see
  CLAUDE.md.
* ``Wörterbuch`` → **dictionary**, ``Saldo`` → **balance**.

The German original addresses the reader informally ("du"); English has no such
distinction, so the tone is plain second person throughout.
"""

from __future__ import annotations

MESSAGES: dict[str, str] = {
    # ---------------------------------------------------------------- Shell
    "app.title": "Finances",
    "nav.report": "Overview",
    "nav.transactions": "Transactions",
    "nav.shared": "Shared",
    "nav.new": "Add",
    "nav.review": "Review",
    "nav.subscriptions": "Subscriptions",
    "nav.settings": "Settings",
    # ------------------------------------------------------------- Recurring
    "common.close": "Close",
    "common.cancel": "Cancel",
    "common.copy": "Copy",
    "common.date": "Date",
    "common.amount": "Amount",
    "common.merchant": "Merchant",
    "common.category": "Category",
    "common.group": "Product group",
    "common.payment_method": "Payment method",
    "common.source": "Source",
    # Payment methods — the only database *values* that get translated. They
    # come from a closed list in the form, not from a keyboard; see
    # app/services/payment_methods.py. "girocard" is a product name and stays.
    "payment.girocard": "girocard",
    "payment.cash": "Cash",
    "payment.credit_card": "Credit card",
    "payment.paypal": "PayPal",
    "payment.transfer": "Bank transfer",
    "payment.direct_debit": "Direct debit",
    "common.qty": "Qty",
    "common.unit": "Unit",
    "common.total": "Total",
    "common.note": "Note",
    "common.optional": "optional",
    "common.expense": "Expense",
    "common.income": "Income",
    "common.refund": "Refund",
    "common.sign_group": "Sign",
    "common.receipt_name": "Name on the receipt",
    "common.receipt_total": "Receipt total",
    "common.footer_tz": "Times in {tz}",
    "common.footer_cents": "Amounts stored in cents",
    # The lower three stay identical in every language on purpose: they show
    # *data* — a product group, a category, a receipt line — and that data
    # lives as free text in a table shared by all users. A translated example
    # would invite a second name for the same drawer.
    "example.amount": "19.99",
    "example.receipt_total": "78.40",
    "example.merchant": "Rewe",
    "example.public_id": "e.g. K7M2Q",
    "example.raw_name": "BADEJUNGE SCH.",
    "example.group": "Käse",
    "example.category": "Lebensmittel",
    # ---------------------------------------------------------------- Log in
    "login.title": "Sign in",
    "login.subtitle": "Finances · reachable inside the tailnet only",
    "login.account": "Account",
    "login.handle": "Username",
    "login.password": "Password",
    "login.submit": "Sign in",
    "login.no_account": "No account? The operator creates accounts on the command line:",
    # ---------------------------------------------------------- Transactions
    "transactions.title": "Latest transactions",
    "transactions.subtitle": (
        "The {count} most recent entries, sorted by transaction date. "
        "Rows with items can be clicked."
    ),
    "transactions.subtitle_empty": "Nothing recorded yet.",
    "transactions.show_items": "Show items",
    "transactions.shared": "shared",
    "transactions.shared_title": "Already shared",
    "transactions.share": "share",
    "transactions.booking": "Transaction",
    "transactions.dialog_label": "Items of this transaction",
    "transactions.source_shared": "shared",
    "transactions.from_person": "from {name}",
    "transactions.of_amount": "of {amount}",
    "transactions.my_part": "My part",
    "transactions.shared_with": "Shared with {name}: {amount}",
    "transactions.empty": "Nothing here yet —",
    "transactions.empty_link": "add something now",
    "transactions.edit": "edit",
    "items.count.one": "{count} item",
    "items.count.other": "{count} items",
    # ------------------------------------------------------ Editing an entry
    "edit.title": "Edit transaction",
    "edit.submit": "Save",
    "edit.amount_label": "Amount",
    "edit.amount_hint": "No sign — expense or income is set next to it.",
    "edit.delete_legend": "Delete transaction",
    "edit.delete_start": "Delete …",
    "edit.delete_confirm": "Delete for good",
    "edit.delete_cancel": "Never mind",
    # ---------------------------------------------------------------- Review
    "review.title": "Review",
    "review.subtitle.one": (
        "{count} receipt without a transaction. Whatever OCR was unsure about is on top."
    ),
    "review.subtitle.other": (
        "{count} receipts without a transaction. Whatever OCR was unsure about is on top."
    ),
    "review.nothing_open": "Nothing pending — every uploaded receipt has been booked.",
    "review.uploaded": "Uploaded",
    "review.receipt": "Receipt",
    "review.status": "Status",
    "review.image": "Image",
    "review.image_present": "present",
    "review.image_purged": "purged",
    "review.empty": "Nothing to review —",
    "review.empty_link": "upload a receipt",
    "review.footer": "A receipt leaves this list as soon as it has been booked",
    # -------------------------------------------------------- Review one receipt
    "review_detail.title": "Review receipt",
    "review_detail.uploaded_at": "uploaded {datetime}",
    "review_detail.already_booked": (
        "This receipt has already been booked: {amount} at {merchant}, {datetime}."
    ),
    "review_detail.to_overview": "To the list",
    "review_detail.image_alt": "Receipt image",
    "review_detail.image_loading": "Loading image…",
    "review_detail.total_label": "Receipt total in euros",
    "review_detail.total_hint": "The printed TOTAL, without a sign.",
    "review_detail.booked_at": "Time printed on the receipt",
    "review_detail.booked_at_hint": "Local time of your account, stored as UTC.",
    "review_detail.category_hint_html": (
        "Applies to the <em>whole</em> receipt and shows up in the transaction list "
        "later. What a single receipt line is, is its product group — the column "
        "below. Suggested from the merchant as long as the field is empty."
    ),
    "review_detail.legend_items": "Items",
    "review_detail.unit_currency": "Unit €",
    "review_detail.total_currency": "Total €",
    "review_detail.credit_short": "Cr",
    "review_detail.credit_title": "Credit: deposit return, discount, coupon",
    "review_detail.learn_short": "Dict",
    "review_detail.learn_title": "Add this assignment to the dictionary",
    "review_detail.add_row": "Add item",
    "review_detail.add_rest": "Remainder as its own item",
    "review_detail.reload_ocr": "Reload suggestion",
    "review_detail.reload_ocr_title": (
        "Discards the table and takes the suggestion from the receipt image again"
    ),
    "review_detail.classify": "Sort out the unknown ones",
    "review_detail.classify_title": (
        "Sends the names without a product group to the language model. What comes "
        "back are suggestions, not assigned product groups."
    ),
    "review_detail.sum_items": "Items:",
    "review_detail.sum_receipt": "Receipt:",
    "review_detail.items_hint": (
        "Items are optional — without them only the receipt total is booked. If you "
        "do enter them, they have to add up exactly; a forgotten item shows up here "
        "instead of months later in an overview."
    ),
    "review_detail.submit": "Book receipt",
    # ------------------------------------------------------------------- Add
    "new.title": "Add",
    "new.subtitle": "Record a transaction or upload a receipt image.",
    "new.legend_transaction": "Transaction",
    "new.amount_label": "Amount in euros",
    "new.booked_at": "Time",
    "new.booked_at_hint": (
        "Leave empty for now. Input is local time of your account and is converted to UTC."
    ),
    "new.submit": "Add transaction",
    "new.legend_receipt": "Receipt",
    "new.files": "Image or images",
    "new.upload": "Upload",
    "new.dedupe_hint": (
        "Deduplicated over the sha256 of the content — uploading the same image "
        "twice creates nothing new."
    ),
    # ---------------------------------------------------------------- Shared
    "shared.title": "Shared",
    "shared.subtitle": (
        "Who owes what to whom. Shared transactions stay in the overview of whoever "
        "recorded them — this page only holds the settlement beside them."
    ),
    "shared.owes_you": "{name} owes you",
    "shared.you_owe": "You owe {name}",
    "shared.settled_up": "{name} — settled up",
    "shared.open_count.one": "1 open item",
    "shared.open_count.other": "{count} open items",
    "shared.open": "Open",
    "shared.with_whom": "With whom",
    "shared.transaction": "Transaction",
    "shared.split": "Split",
    "shared.mode_even": "50/50",
    "shared.mode_full": "in full",
    "shared.item_subset": "{count} of {total} items",
    "shared.mode_reverse": "taken on",
    "shared.settle": "settled",
    "shared.revoke_title": "Undo this share",
    "shared.none_open": "Nothing open. You share transactions from the",
    "shared.none_open_link": "transaction list",
    "shared.already_settled": "Already settled ({count})",
    "shared.unsettle": "undo",
    # --- Subscriptions ---------------------------------------------------
    # The placeholder examples (Netflix) stay identical in every language —
    # they are data, not interface.
    "subs.title": "Subscriptions",
    "subs.subtitle": (
        "Recurring transactions. They appear on their own once they are due — "
        "the next time you open this page."
    ),
    "subs.monthly_total": "Fixed costs per month",
    "subs.monthly_income": "Recurring income",
    "subs.count.one": "1 subscription",
    "subs.count.other": "{count} subscriptions",
    "subs.add": "Add subscription",
    "subs.none": "No subscriptions yet.",
    "subs.next_due": "next on {date}",
    "subs.no_next_due": "nothing further due",
    "subs.open_count.one": "1 due, not yet booked",
    "subs.open_count.other": "{count} due, not yet booked",
    "subs.paused": "paused",
    "subs.ended": "ends {date}",
    "subs.shared_with": "shared with {name}",
    "subs.rhythm_week.one": "weekly",
    "subs.rhythm_week.other": "every {count} weeks",
    "subs.rhythm_month.one": "monthly",
    "subs.rhythm_month.other": "every {count} months",
    "subs.rhythm_year.one": "yearly",
    "subs.rhythm_year.other": "every {count} years",
    # --- Form ---
    "subs.form_new": "New subscription",
    "subs.form_edit": "Edit subscription",
    "subs.f_name": "Name",
    "subs.f_name_hint": "e.g. Netflix",
    "subs.f_merchant": "Merchant on the transaction",
    "subs.f_merchant_hint": "empty = same as the name",
    "subs.f_amount": "Amount",
    "subs.f_sign_out": "Expense",
    "subs.f_sign_in": "Income",
    "subs.f_category": "Category",
    "subs.f_payment": "Payment method",
    "subs.f_note": "Note",
    "subs.f_rhythm": "Rhythm",
    "subs.f_every": "every",
    "subs.f_unit_week": "weeks",
    "subs.f_unit_month": "months",
    "subs.f_unit_year": "years",
    "subs.f_anchor_day": "on day",
    "subs.f_anchor_day_hint": (
        "empty = day of the start date. The 31st moves to the last day in short months."
    ),
    "subs.f_anchor_month": "in month",
    "subs.f_starts_on": "Starts",
    "subs.f_active": "running",
    "subs.f_share": "Split",
    "subs.f_share_none": "do not split",
    "subs.f_share_id": "User ID",
    "subs.f_share_hint": "Applies from the next due date. Existing splits stay as they are.",
    "subs.f_icon": "Icon",
    "subs.f_icon_domain": "Domain of the service",
    "subs.f_icon_domain_hint": (
        "Fetched once from the service itself and kept here afterwards. No "
        "detour via a favicon service — that one would learn which "
        "subscriptions run here. If it fails, the letter tile stays."
    ),
    "subs.f_icon_fetch": "fetch",
    "subs.f_icon_upload": "own image",
    "subs.f_icon_remove": "Remove icon",
    "subs.f_icon_after_save": "An icon can be set once the subscription is saved.",
    "subs.save": "Save",
    "subs.cancel": "Cancel",
    "subs.edit": "edit",
    "subs.end": "end",
    "subs.delete_title": "Delete subscription (transactions stay)",
    # --- Ending, also retroactively ---
    "subs.end_title": "End subscription",
    "subs.end_hint": (
        "Last due date that still counts. If it is in the past, the "
        "transactions after it are removed again."
    ),
    "subs.end_last": "Last due date",
    "subs.end_confirm": "End it",
    # --------------------------------------------------------- Share dialogue
    "share.title": "Share transaction",
    "share.public_id_label": "User ID of the other person",
    "share.recent": "Recently:",
    "share.mode_even": "50/50",
    "share.mode_full": "Reimburse in full",
    "share.mode_reverse": "I owe",
    "share.items_legend": "Which items? (leave alone to share all)",
    "share.items_all": "all",
    "share.items_none": "none",
    "share.note_optional": "(optional)",
    "share.submit": "Share",
    # -------------------------------------------------------------- Settings
    "settings.title": "Settings",
    "settings.signed_in_as": "signed in as",
    "settings.public_id": "User ID",
    "settings.public_id_hint": (
        "This is your handle for sharing. Pass it on when someone wants to share a "
        "transaction with you — there is deliberately no user list in which people "
        "find each other."
    ),
    "settings.token": "API token",
    "settings.token_hint_html": (
        "For access without a browser — iPhone shortcuts, <code>curl</code>, scripts. "
        "Send it as a header: <code>Authorization: Bearer &lt;token&gt;</code>. "
        "You do not need it in the browser; there your sign-in counts."
    ),
    "settings.reveal": "Show",
    "settings.hide": "Hide",
    "settings.token_created": "Created on {date}.",
    "settings.rotate_summary": "Renew token",
    "settings.rotate_hint_html": (
        "The old token stops working <strong>immediately</strong>. Every shortcut "
        "you set up has to be filled in again. Your sign-in in the browser stays — "
        "those are two different things."
    ),
    "settings.rotate_button": "Renew token now",
    "settings.password": "Password",
    "settings.no_password_html": (
        "No password has been set for this account yet. Signing in only works after "
        "<code>python -m app.users passwd {handle}</code>."
    ),
    "settings.password_current": "Current password",
    "settings.password_new": "New password",
    "settings.password_min": "(at least 8 characters)",
    "settings.password_submit": "Change password",
    "settings.language": "Language",
    "settings.language_hint": (
        "Applies to your interface and to the messages of the API. Categories and "
        "product groups stay exactly as they were entered — they are data, shared "
        "by all users, not labels."
    ),
    "settings.language_submit": "Apply language",
    "settings.timezone": "Time zone",
    "settings.timezone_hint": (
        "Applies to the display **and** to the month boundaries of the report: a "
        "transaction from 1 March, 00:30 local time belongs to March. Storage stays "
        "UTC throughout — changing this changes no data, only how it is grouped."
    ),
    "settings.timezone_submit": "Apply time zone",
    "settings.theme": "Colour",
    "settings.theme_hint": (
        "Four colour worlds. Whether the light or the dark variant applies is "
        "still up to your operating system — the colour picks the hue, not the "
        "brightness."
    ),
    "settings.theme_submit": "Apply colour",
    "theme.nachtblau": "Midnight blue",
    "theme.graphit": "Graphite",
    "theme.moos": "Moss",
    "theme.pflaume": "Plum",
    "settings.devices": "Signed-in devices",
    "settings.device": "Device",
    "settings.last_seen": "Last seen",
    "settings.expires": "Expires",
    "settings.device_unknown": "Unknown",
    "settings.this_session": "this session",
    "settings.logout": "Sign out",
    "settings.logout_all": "Sign out on all other devices",
    # -------------------------------------------------------------- Overview
    "report.title": "Overview",
    "report.h1": "Overview · {label}",
    "report.period_month": "Month",
    "report.period_year": "Year",
    "report.context.one": "{label} · {count} transaction",
    "report.context.other": "{label} · {count} transactions",
    "report.context_empty": "{label} · nothing recorded",
    "report.prev_period": "Previous period",
    "report.next_period": "Next period",
    "report.saldo_period": "Balance, {period}",
    "report.vs_prev_month": "compared with the previous month",
    "report.vs_prev_year": "compared with the previous year",
    "report.income": "Income",
    "report.expenses": "Expenses",
    "report.avg_per_day": "Avg. per day",
    "report.over_days.one": "over {count} day",
    "report.over_days.other": "over {count} days",
    "report.other_currencies": "Only {currency} is evaluated. Not included:",
    "report.other_currencies_tail": (
        "Adding up amounts in different currencies would produce a meaningless number."
    ),
    "report.ring_title": "Where the money goes",
    "report.ring_sub": (
        "Category of the whole transaction, not the product group of a single item. "
        "A click opens the product groups inside it."
    ),
    "report.ring_aria": (
        "Expenses by category, {label}. The values are listed beside it in the legend."
    ),
    "report.total_saldo": "Total balance",
    "report.ring_note_html": (
        "<strong>Total balance</strong> is the sum of every recorded transaction{since} "
        "— not an account balance. This app only knows what was entered here."
    ),
    "report.ring_note_since": " since {date}",
    "report.twelve_months": "Twelve months",
    "report.twelve_months_sub": "Clicking a month opens its overview.",
    "report.bars_aria": (
        "Income and expenses of the last twelve months. The values are in the table below."
    ),
    "report.bar_title": "{label}: expenses {expense}, income {income}",
    "report.peak": "Tallest bar: {amount}",
    "report.top_merchants": "Top merchants",
    "report.top_groups": "Top product groups",
    "report.top_groups_sub": "From the line items — transactions with items only.",
    "report.table_toggle": "Numbers as a table",
    "report.table_categories": "Expenses by category · {label}",
    "report.share": "Share",
    "report.sum": "Total",
    "report.curve_table": "Balance over time · {label}",
    "report.day": "Day",
    "report.month": "Month",
    "report.change": "Change",
    "report.saldo": "Balance",
    "report.days_plural": "Days",
    "report.months_plural": "Months",
    "report.curve_hint_html": (
        "Cumulative over <strong>all</strong> recorded transactions, not only over "
        "{label} — “Opening balance” is the balance at the end of the period before. "
        "{unit} without a transaction are left out; the balance does not move there."
    ),
    "report.empty": "There is nothing to show for {label} —",
    "report.empty_link": "add something now",
    "report.drilldown_share": "{share} of expenses",
    "report.drilldown_hint": (
        "“{no_items}” are transactions without line items, “{no_group}” are line "
        "items that are nothing in the dictionary yet."
    ),
    "report.dialog_label": "Product groups of this category",
    "report.footer": (
        "Month boundaries in {tz} · amounts stored in cents · “Total balance” is the "
        "sum of every recorded transaction, not an account balance"
    ),
    "report.no_category": "no category",
    "report.no_group": "no product group",
    "report.no_items": "no items",
    "report.unassigned": "unassigned",
    "report.other_bucket": "Other",
    "report.no_merchant": "no merchant",
    "report.today": "Today",
    "report.before_short": "before",
    "report.before_long": "Opening balance",
    "report.month_label": "{month} {year}",
    "report.year_label": "Year {year}",
    "month.1": "January",
    "month.2": "February",
    "month.3": "March",
    "month.4": "April",
    "month.5": "May",
    "month.6": "June",
    "month.7": "July",
    "month.8": "August",
    "month.9": "September",
    "month.10": "October",
    "month.11": "November",
    "month.12": "December",
    "month.abbr.1": "Jan",
    "month.abbr.2": "Feb",
    "month.abbr.3": "Mar",
    "month.abbr.4": "Apr",
    "month.abbr.5": "May",
    "month.abbr.6": "Jun",
    "month.abbr.7": "Jul",
    "month.abbr.8": "Aug",
    "month.abbr.9": "Sep",
    "month.abbr.10": "Oct",
    "month.abbr.11": "Nov",
    "month.abbr.12": "Dec",
    # ------------------------------------------------------------ API errors
    "error.not_authenticated": "Not signed in — bearer token or a valid session required",
    "error.login_failed": "Wrong username or password",
    "error.current_password_wrong": "Current password is wrong",
    "error.file_required": "At least one file in the 'file' field is required",
    "error.receipt_not_found": "Receipt not found",
    "error.image_purged": "The image has already been purged from disk",
    "error.image_missing": "The image file is missing on disk",
    "error.transaction_not_found": "Transaction not found",
    "error.no_such_user": "There is nobody with that user ID",
    "error.share_not_found": "Share not found",
    "error.only_owner_may_revoke": (
        "Only whoever recorded the transaction can undo the share"
    ),
    "error.sum_mismatch": (
        "Line items add up to {actual} cents, the receipt says {expected} cents "
        "(difference {difference})"
    ),
    "error.share_self": "You cannot share with yourself",
    "error.share_zero": "A share of 0 cents is not an arrangement",
    "error.share_mode": "Unknown mode {mode}",
    "error.share_mode_allowed": "Unknown mode {mode}, allowed are {allowed}",
    "error.share_no_items": "Without an item there is nothing to share",
    "error.share_item_unknown": "A selected item does not belong to this transaction",
    "error.share_duplicate": "This transaction is already shared with this person",
    "error.edit_settled_share": (
        "This transaction has a settled share — real money changed hands, so "
        "it stays as it is"
    ),
    "error.edit_amount_open_share": (
        "Amount and currency are fixed while a share hangs on this "
        "transaction. Revoke the share, correct it, share again"
    ),
    "error.edit_amount_line_items": (
        "Amount and currency are fixed while items hang on this transaction — "
        "otherwise the items would no longer add up"
    ),
    "error.delete_subscription": (
        "A subscription booking would come back on the next page view, because "
        "open due dates are derived. Set an end date on the subscription"
    ),
    "error.classifier_unavailable": (
        "No ANTHROPIC_API_KEY set — classification is switched off."
    ),
    "error.llm_unreachable": "Language model unreachable: {detail}",
    "error.alias_empty": "The name {name} normalises to an empty key",
    "error.unknown_language": "Unknown language {language}",
    "error.unknown_timezone": "Unknown time zone {timezone}",
    "error.unknown_theme": "Unknown colour {theme}",
    "error.subscription_not_found": "Subscription not found",
    "error.subscription_end_before_start": "The end date cannot precede the start date",
    "error.subscription_interval": "Unknown interval {unit}, allowed are {allowed}",
    "error.icon_domain_invalid": "{domain} does not look like a domain",
    "error.icon_domain_blocked": "{domain} does not point to the open internet",
    "error.icon_not_found": "No usable icon found at {domain}",
    "error.icon_not_an_image": "That is not a PNG, JPEG, GIF or ICO",
    "error.icon_too_large": "Image is larger than {limit} KB",
    "error.icon_missing": "This subscription has no icon",
    # -------------------------------------------------------------- JS texts
    "js.session_expired": "Session expired — please sign in again.",
    "js.session_expired_redirect": "Session expired — continuing to the sign-in page.",
    "js.error": "Error {status}: {detail}",
    "js.network_error": "Network error: {message}",
    "js.amount_unreadable": "Amount not readable — e.g. 19.99",
    "js.amount_too_large": "Amount is unrealistically large",
    "js.login_failed": "Wrong username or password.",
    "js.amount_zero": "Amount is 0.",
    "js.saved": "{amount} at {merchant} saved{again}.",
    "js.again_existing": " (already existed)",
    "js.no_file": "No file selected.",
    "js.uploading.one": "Uploading {count} file…",
    "js.uploading.other": "Uploading {count} files…",
    "js.upload_fresh": "{count} saved",
    "js.upload_known": "{count} already known",
    "js.upload_done": "{parts}. OCR is running in the background.",
    "js.settle_failed": "Could not be marked as settled",
    "js.unsettle_failed": "Could not be reset",
    "js.delete_failed": "Could not be removed",
    "js.revoke_confirm": "Undo this share? The item disappears for both of you.",
    "js.share_other_person": "the other person",
    "js.share_owes_you": "{who} will then owe you {amount}.",
    "js.share_you_owe": "You will then owe {who} {amount}.",
    "js.subs_save_failed": "Could not save the subscription",
    "js.subs_delete_confirm": (
        "Delete this subscription? The transactions it already created stay — "
        "to get rid of those, end the subscription on a date instead."
    ),
    "js.subs_icon_failed": "Could not set the icon",
    "js.subs_end_failed": "Could not end the subscription",
    "js.subs_backfill.one": "Creates 1 transaction retroactively ({amount}).",
    "js.subs_backfill.other": "Creates {count} transactions retroactively ({amount}).",
    "js.subs_backfill_none": "Creates no transaction for now.",
    "js.subs_end_removes.one": "1 transaction will be removed ({amount}).",
    "js.subs_end_removes.other": "{count} transactions will be removed ({amount}).",
    "js.subs_end_removes_none": "No transaction will be removed.",
    "js.subs_end_keep": "keep",
    "js.subs_end_blocked": "Stays no matter what:",
    "js.subs_blocked_settled_share": "settled split — money has changed hands",
    "js.subs_blocked_attachment": "a receipt is attached",
    "js.share_needs_items": "Please select at least one item.",
    "js.share_needs_id": "Please enter the user ID of the other person.",
    "js.edit_saved": "Saved.",
    "js.edit_failed": "Could not be saved",
    "js.edit_nothing": "Nothing changed.",
    "js.edit_needs_merchant": "Merchant and payment method must not be empty.",
    "js.edit_locked_settled": (
        "This transaction has a settled share — real money changed hands, "
        "so it stays as it is."
    ),
    "js.edit_amount_locked_share": (
        "Amount and currency are fixed while a share hangs on this "
        "transaction: the share is stored as a number and would not follow "
        "along. Revoke the share, correct it, share again."
    ),
    "js.edit_amount_locked_items": (
        "Amount and currency are fixed while items hang on this transaction — "
        "otherwise the items would no longer add up."
    ),
    "js.del_intro": "Delete {amount}. That also removes:",
    "js.del_only_row": "Delete {amount}. Nothing else hangs on it.",
    "js.del_items.one": "1 item",
    "js.del_items.other": "{count} items",
    "js.del_shares": "the shared entry with {names} — the row there disappears",
    "js.del_receipts.one": "1 receipt returns to /pruefen as unbooked",
    "js.del_receipts.other": "{count} receipts return to /pruefen as unbooked",
    "js.del_receipts_purged.one": "1 of them without an image — already cleared away",
    "js.del_receipts_purged.other": "{count} of them without an image — already cleared away",
    "js.del_blocked_settled_share": (
        "Cannot be deleted: a share is settled, real money changed hands."
    ),
    "js.del_blocked_subscription": (
        "Cannot be deleted: this is a subscription booking. It would come back "
        "on the next page view — set an end date on the subscription instead."
    ),
    "js.del_preview_failed": "Preview could not be loaded",
    "js.del_failed": "Could not be deleted",
    "js.transaction": "Transaction",
    "js.copied": "{label} copied.",
    "js.copy_failed": "{label} could not be copied — please select it by hand.",
    "js.public_id": "User ID",
    "js.token": "Token",
    "js.rotate_confirm": "Generate a new token? The old one stops working immediately.",
    "js.token_rotated": "New token generated — now copy it into your shortcuts.",
    "js.password_changed": "Password changed.",
    "js.logout_all_confirm": "Sign out on all other devices?",
    "js.language_saved": "Language changed.",
    "js.timezone_saved": "Time zone changed.",
    "js.image_not_loadable": "Image not loadable: {message}",
    "js.name_unsure_title": (
        "Recognition was unsure about this name — please check it against the "
        "receipt before it goes into the dictionary."
    ),
    "js.remove_row": "Remove row",
    "js.no_items": "no items",
    "js.sums_up": "adds up",
    "js.difference": "Difference {amount}",
    "js.draft_saved": "Draft saved in this browser ({time}).",
    "js.rest_item": "Remainder",
    "js.total_missing": "Receipt total is missing or unreadable.",
    "js.total_zero": "Receipt total is 0.",
    "js.item_no_total": "Item {index} ({name}) has no readable total.",
    "js.items_mismatch": (
        "Items add up to {items}, the receipt says {receipt}. Difference {difference}."
    ),
    "js.booked": "{amount} booked{again}.{learned} Back to the queue…",
    "js.again_booked": " (was already booked)",
    "js.learned.one": " {count} dictionary entry saved.",
    "js.learned.other": " {count} dictionary entries saved.",
    "js.proposal_not_loadable": "Suggestion not loadable: {message}",
    "js.no_lines": "No items were recognised in the receipt image — please enter them by hand.",
    "js.no_ocr": "There is no OCR result for this receipt (status {status}).",
    "js.lines_taken.one": "{count} item taken from the receipt image",
    "js.lines_taken.other": "{count} items taken from the receipt image",
    "js.merchant_taken": "merchant “{merchant}”",
    "js.names_unsure.one": "{count} name read with low confidence — marked in red",
    "js.names_unsure.other": "{count} names read with low confidence — marked in red",
    "js.total_not_confident": (
        "the recognised receipt total does not add up — please check the total and the rows"
    ),
    "js.nothing_to_classify": "No item without a product group — nothing to sort out.",
    "js.classifying": "Sorting {count} names…",
    "js.classified": "{classified} of {requested} sorted",
    "js.classified_skipped": ", {count} were already in the dictionary",
    "js.classified_undecided": ", {count} left undecided",
    "js.classified_tail": (
        ". Suggestions appear as a chip below the name — a click accepts them."
    ),
    "js.classify_failed": "Sorting failed: {message}",
}
