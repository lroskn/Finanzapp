"""UUIDv7 nach RFC 9562.

Zeitsortierte IDs: der Zeitstempel steht in den oberen Bits, damit fortlaufend
erzeugte Schlüssel im B-Tree beieinanderliegen statt den Index zu zerstreuen.

``uuid.uuid7()` gibt es ab CPython 3.14. Solange die App auf 3.12 läuft, greift
die eigene Implementierung. Sobald der Interpreter es mitbringt, wird
automatisch die Standardbibliothek verwendet.

Layout (128 bit):
    48  unix_ts_ms      Millisekunden seit Epoch
     4  version         konstant 0b0111
    12  rand_a          Zufall
     2  variant         konstant 0b10
    62  rand_b          Zufall
"""

from __future__ import annotations

import os
import time
import uuid
from typing import Callable

_stdlib_uuid7: Callable[[], uuid.UUID] | None = getattr(uuid, "uuid7", None)


def _uuid7_fallback() -> uuid.UUID:
    unix_ts_ms = time.time_ns() // 1_000_000
    rand = int.from_bytes(os.urandom(10), "big")

    rand_a = (rand >> 62) & 0x0FFF  # 12 bit
    rand_b = rand & 0x3FFF_FFFF_FFFF_FFFF  # 62 bit

    value = (unix_ts_ms & 0xFFFF_FFFF_FFFF) << 80
    value |= 0x7 << 76  # Version 7
    value |= rand_a << 64
    value |= 0b10 << 62  # RFC-9562-Variante
    value |= rand_b

    return uuid.UUID(int=value)


def uuid7() -> uuid.UUID:
    """Neue UUIDv7. Fällt nie auf uuid4 zurück — der Fallback ist selbst v7."""
    if _stdlib_uuid7 is not None:  # pragma: no cover - abhängig von der Version
        return _stdlib_uuid7()
    return _uuid7_fallback()


def timestamp_ms(value: uuid.UUID) -> int:
    """Liest den Zeitstempel aus einer UUIDv7 zurück. Praktisch fürs Debugging."""
    if value.version != 7:
        raise ValueError(f"UUID hat Version {value.version}, erwartet 7")
    return value.int >> 80
