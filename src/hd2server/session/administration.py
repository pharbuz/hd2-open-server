"""Who has to leave the game, and what the administrator can order from inside it.

An administrator is a player who gave the password (``adminlogin`` in the client's console) and
then sends commands (``svcmd``). See docs/reference/message-fields.md, "The administrator".
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Mapping
from hmac import compare_digest
from time import monotonic

from hd2server.session import messages, reports, rules
from hd2server.session.peer import Peer
from hd2server.session.rounds import Rounds
from hd2server.session.settings import SessionSettings

# How often the original looks for players who have to go, and how often a ping may be too high.
_CHECK_INTERVAL, _SLOW_CHECKS = 3.0, 2  # [CONFIRMED: static, 0x786320]
_PASSWORD_PAUSE = 3.0  # Seconds after a wrong password, against guessing; local policy.
_WORD = re.compile(rb'"([^"]*)"?|([^ \t]+)')
_BEFORE_WORDS = b" \t>"
_ADMINISTRATOR_SLOT = 0xFFFFFFFF
_LOG = logging.getLogger(__name__)


class Administration:
    """Send players away: for a slow connection, for doing nothing, or by order."""

    def __init__(
        self,
        peers: Mapping[int, Peer],
        broadcast: Callable[[bytes], None],
        tell: Callable[[Peer, bytes], None],
        rounds: Rounds,
    ) -> None:
        self._peers = peers  # The host's own, by connection number.
        self._broadcast = broadcast
        self._tell = tell
        self._rounds = rounds
        self.password = b""  # Empty: nobody can become the administrator.
        self.max_ping = 0  # Milliseconds; 0: any.
        self.max_inactivity = 0  # Seconds; 0: any.
        self._checked_at = 0.0
        # Called with the name of the wanted map, or None for the next one. False: no such map.
        self.choose_map: Callable[[str | None], bool] | None = None

        # The present rules, and what is called with new ones and how often to tell the players.
        self.rules: Callable[[], SessionSettings] = SessionSettings
        self.change_rules: Callable[[SessionSettings, int], None] | None = None

    def look(self, now: float) -> None:
        """Look from time to time for players who have to go."""
        if now - self._checked_at >= _CHECK_INTERVAL:
            self._checked_at = now
            self.check(now)

    def check(self, now: float) -> None:
        """Tell players with a slow connection, and those who do nothing, to go."""
        for peer in [peer for peer in self._peers.values() if peer.in_game]:
            if 0 < self.max_ping < peer.answer_time:
                peer.slow_checks += 1
            if peer.slow_checks > _SLOW_CHECKS:
                self._send_away(peer, messages.HIGH_PING)
            if 0 < self.max_inactivity <= now - peer.active_at:
                peer.active_at = now
                self._send_away(peer, messages.INACTIVITY)

    def _send_away(self, peer: Peer, reason: int) -> None:
        """Like the original server, leave the rest to the client, which ends its connection."""
        self._broadcast(messages.removed(peer.number, reason))
        _LOG.info("player told to go", extra={"slot": peer.number, "reason": reason})

    def log_in(self, peer: Peer, password: bytes) -> None:
        """Answer the password. A wrong one takes no rights away, as on the original."""
        now = monotonic()
        if now < peer.password_after:
            return
        accepted = bool(self.password) and compare_digest(password, self.password)
        peer.is_administrator |= accepted
        if not accepted:
            peer.password_after = now + _PASSWORD_PAUSE
        self._tell(peer, messages.password_answer(accepted))
        _LOG.info("administrator's password", extra={"slot": peer.number, "accepted": accepted})

    def run(self, peer: Peer, line: bytes) -> None:
        """Carry out a command.

        The original asks only the client whether its player may do this, so that anybody could;
        here the server has to know the player as the administrator.
        """
        if not peer.is_administrator:
            _LOG.warning("command without the password", extra={"slot": peer.number})
            return
        command, rest = _first_word(line.lstrip(_BEFORE_WORDS))
        argument = _first_word(rest.lstrip(_BEFORE_WORDS))[0]
        done = True
        match command.lower():
            case b"kickplayer":
                done = self._kick(argument)
            case b"restart":
                done = self._rounds.restart(monotonic())
            case b"nextmap":
                done = self._next_map(argument)
            case b"asay" if 0 < len(rest) <= reports.MAX_CHAT:
                # With the space before the text, as recorded.
                self._broadcast(messages.chat(reports.Chat(_ADMINISTRATOR_SLOT, 0, False, rest)))
            case other if rules.is_rule(other):
                done = self._change_rules(line)
            case _:
                command, done = b"unknown", False
        # Not what else was typed: it may be a password in the wrong place.
        word = command.decode("latin-1")
        _LOG.info("command", extra={"slot": peer.number, "command": word, "done": done})

    def _kick(self, who: bytes) -> bool:
        """Send a player away by the slot, or by the whole name, which has no digit in front."""
        if who[:1].isdigit():
            found = self._peers.get(int(who)) if who.isdigit() else None
        else:
            named = [p for p in self._peers.values() if p.name == who]
            found = min(named, key=lambda p: p.number, default=None)
        if found is not None:
            self._send_away(found, messages.ADMINISTRATOR)
        return found is not None

    def _change_rules(self, line: bytes) -> bool:
        """Change one rule or, like the original, all that the line has, up to another word."""
        present = self.rules()
        new, times, done = present, 0, False
        while True:
            command, line = _first_word(line.lstrip(_BEFORE_WORDS))
            if not rules.is_rule(command):
                break
            argument, line = _first_word(line.lstrip(_BEFORE_WORDS))
            change = rules.changed(new, command, argument)
            if change is not None:
                (new, is_told), done = change, True
                times += is_told
        if done and self.change_rules is not None:
            self.change_rules(new, times)
        return done

    def _next_map(self, name: bytes) -> bool:
        if self.choose_map is None or not self.choose_map(name.decode("latin-1") or None):
            return False
        self._rounds.leave_map()
        return True


def _first_word(line: bytes) -> tuple[bytes, bytes]:
    """Split off a word, or what stands between quotation marks."""
    found = _WORD.match(line)
    if found is None:
        return b"", line
    return found[1] if found[1] is not None else found[2], line[found.end() :]
