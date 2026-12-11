"""Parser for ``ServerLauncher.dat`` — launcher localization/strings file.

Format (confirmed against the shipped file): UTF-16LE text, CRLF line endings.
Lines starting with ``;`` are comments; every other non-empty line is
``<id> "<text>"`` where ``id`` is an integer message id and ``<text>`` is a
double-quoted string (``%i``/``%s`` are printf-style placeholders).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LauncherMessage:
    id: int
    text: str


@dataclass(frozen=True)
class LauncherStrings:
    messages: tuple[LauncherMessage, ...]

    def by_id(self, message_id: int) -> str | None:
        for message in self.messages:
            if message.id == message_id:
                return message.text
        return None


def parse_launcher_dat(source: str | Path) -> LauncherStrings:
    """Parse ``ServerLauncher.dat`` (UTF-16LE) from a ``Path`` or raw string."""
    if isinstance(source, Path):
        text = source.read_text(encoding="utf-16")
    else:
        text = source

    messages: list[LauncherMessage] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(";"):
            continue
        message_id, _, rest = stripped.partition(" ")
        text_part = rest.strip().strip('"')
        messages.append(LauncherMessage(id=int(message_id), text=text_part))
    return LauncherStrings(messages=tuple(messages))
