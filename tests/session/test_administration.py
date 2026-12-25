"""The administrator: the password, the commands, and who may give them.

The answers are those of the original server to scripted players on Burma1 (2026-12-25).
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from hd2server.bits import BitWriter
from hd2server.session import administration, messages, reports
from hd2server.session import host as gs
from hd2server.session import peer as peer_module
from hd2server.session.maps import AFRICA1
from hd2server.session.rounds import Phase
from hd2server.session.settings import build_settings
from scripted_players import AFRICA1_ENTRY, SETTINGS, ScriptedClient, duel, hosting, run_exchange


def _line(subtype: int, text: bytes, slot: int | None = None) -> bytes:
    writer = BitWriter()
    writer.add(20, 5)
    writer.add(subtype, 32)
    if slot is not None:
        writer.add(slot, 5)
    writer.text(text)
    writer.add(19, 5)
    return writer.value.to_bytes((writer.width + 7) // 8, "little")


def _password(slot: int, text: bytes) -> bytes:
    return _line(7, text, slot)


def _command(text: bytes) -> bytes:
    return _line(8, text)


def _asay(text: bytes) -> bytes:
    return messages.chat(reports.Chat(0xFFFFFFFF, 0, False, text))


def test_messages_of_the_client() -> None:
    assert reports.parse_client_message(_password(3, b"wrong")) == reports.Password(3, b"wrong")
    assert reports.parse_client_message(_command(b"a" * 127)) == reports.Command(b"a" * 127)
    for text in (b"", b"a" * 128, b"asay\n"):
        assert reports.parse_client_message(_command(text)) is None
    assert reports.parse_client_message(_command(b"restart")[:-3]) is None


def test_answers_match_the_recording() -> None:
    assert messages.password_answer(False).hex() == "74020000000000006002"
    assert messages.password_answer(True).hex() == "74020000200000006002"
    assert messages.removed(2, messages.ADMINISTRATOR).hex() == "3402000000000000400000006002"
    assert _asay(b" second one").hex() == "94000000e0ffffff1f00000000c85cd9d89b1b19c89b5b19c004"


def test_only_who_knows_the_password_gives_orders(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(peer_module, "_MESSAGE_BURST", 20)
    monkeypatch.setattr(administration, "_PASSWORD_PAUSE", 0.0)

    async def exchange() -> None:
        async with hosting() as host:
            anna, bert = await duel(host)
            said = _asay(b" second one")
            await anna.say(_password(0, b""))  # Not even a message.
            await anna.say(_password(0, b"hd2adm"))  # Nobody can, without a password.
            await anna.until(lambda: messages.password_answer(False) in anna.reliable)
            host.administration.password = b"hd2adm"
            await anna.say(_password(0, b"wrong"))
            await anna.say(_password(1, b"hd2adm"))  # In the name of another player.
            await anna.say(_command(b"asay second one"))
            await anna.settle()
            await bert.settle()
            assert said not in anna.reliable + bert.reliable
            assert messages.password_answer(True) not in anna.reliable + bert.reliable
            await anna.say(_password(0, b"hd2adm"))
            await anna.say(_command(b"asay second one"))
            for client in (anna, bert):
                await client.until(lambda c=client: said in c.reliable)  # type: ignore[misc]
            # A wrong word takes nothing away; the other players have no part in it.
            await anna.say(_password(0, b"wrong"))
            await anna.say(_command(b"asay again"))
            await bert.until(lambda: _asay(b" again") in bert.reliable)
            assert not host._peers[1].is_administrator
            assert messages.password_answer(True) not in bert.reliable

    run_exchange(exchange)


@pytest.mark.parametrize(
    ("line", "slot"),
    [
        (b"kickplayer 1", 1),
        (b"  KickPlayer\t1 now", 1),
        (b"kickplayer Bert", 1),
        (b'kickplayer "Bert"', 1),
        (b"kickplayer 0", 0),  # Himself.
        (b"kickplayer bert", None),
        (b"kickplayer 30", None),
        (b"kickplayer 1x", None),
        (b"kickplayer " + b"9" * 110, None),
        (b"kickplayer", None),
        (b'kickplayer "', None),
        (b"nonsense 7", None),
        (b"asay", None),
        (b"asay " + b"a" * 99, None),
        (b"nextmap", None),  # Nothing can choose a map here.
        (b" ", None),
    ],
)
def test_players_are_told_to_go(line: bytes, slot: int | None) -> None:
    async def exchange() -> None:
        async with hosting() as host:
            await duel(host)
            told: list[bytes] = []
            host.administration._broadcast = told.append
            peer = host._peers[0]
            peer.is_administrator = True
            host.administration.run(peer, line)
            assert told == ([] if slot is None else [messages.removed(slot, 0)])
            assert list(host._peers) == [0, 1]  # The clients leave by themselves.

    run_exchange(exchange)


def test_passwords_cannot_be_guessed_quickly(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 100.0
    monkeypatch.setattr(administration, "monotonic", lambda: now)

    async def exchange() -> None:
        nonlocal now
        async with hosting() as host:
            await duel(host)
            rules, peer = host.administration, host._peers[0]
            told: list[bytes] = []
            rules._tell = lambda _, body: told.append(body)
            rules.password = b"hd2adm"
            rules.log_in(peer, b"wrong")
            now += 2.9
            rules.log_in(peer, b"hd2adm")
            assert told == [messages.password_answer(False)] and not peer.is_administrator
            now += 0.2
            rules.log_in(peer, b"hd2adm")
            assert told[1:] == [messages.password_answer(True)] and peer.is_administrator

    run_exchange(exchange)


def test_a_map_without_starts_can_be_left_but_not_restarted() -> None:
    async def exchange() -> None:
        async with hosting(points=False) as host:
            await ScriptedClient(host).load()
            chosen: list[int] = []
            host.administration.choose_map = lambda name: True
            host.rounds.on_map_over = lambda: chosen.append(1)
            admin = host._peers[0]
            admin.is_administrator = True
            host.administration.run(admin, b"restart")
            assert host.rounds.phase is Phase.PLAYING
            host.rounds.advance(gs.monotonic())
            assert not chosen
            host.administration.run(admin, b"nextmap")
            host.rounds.advance(gs.monotonic())
            assert chosen

    run_exchange(exchange)


def test_the_log_tells_no_passwords(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("INFO", logger="hd2server")

    async def exchange() -> None:
        async with hosting() as host:
            await duel(host)
            rules, peer = host.administration, host._peers[0]
            rules.password = b"hd2adm"
            for word in (b"hd2adn", b"hd2adm"):
                rules.log_in(peer, word)
                peer.password_after = 0.0
            for line in (b"hd2adm", b"adminlogin hd2adm", b"kickplayer hd2adm"):
                rules.run(peer, line)
            told = " ".join(str(record.__dict__) for record in caplog.records)
            assert "kickplayer" in told and "hd2ad" not in told

    run_exchange(exchange)


def test_the_round_begins_again_at_once() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna, bert = await duel(host)
            host.administration.run(host._peers[0], b"restart")
            assert host.rounds.phase is Phase.PLAYING  # Not the administrator.
            host._peers[0].is_administrator = True
            host.administration.run(host._peers[0], b"restart")
            for client in (anna, bert):
                await client.wait_for(12)
                assert messages.round_restart() in client.reliable
                assert not any(body == messages.round_over(0) for body in client.reliable)
            assert host.rounds.phase is Phase.WARM_UP and host.rounds.over == 0

    run_exchange(exchange)


def test_players_leave_the_map_when_the_next_one_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna, _ = await duel(host)
            asked: list[str | None] = []
            ready = False
            burma = build_settings(replace(AFRICA1_ENTRY, name="Burma1"))

            def choose(name: str | None) -> bool:
                asked.append(name)
                return name != "Nowhere"

            def map_over() -> None:
                if ready:
                    host.set_map(burma, AFRICA1)

            host.administration.choose_map, host.rounds.on_map_over = choose, map_over
            admin = host._peers[0]
            admin.is_administrator = True
            host.administration.run(admin, b"nextmap Nowhere")
            host.rounds.advance(gs.monotonic())
            host.administration.run(admin, b"nextmap Burma1")
            host.administration.run(admin, b"nextmap")
            await anna.settle()
            assert asked == ["Nowhere", "Burma1", None]
            assert messages.next_map(burma) not in anna.reliable
            ready = True
            await anna.wait_for(12)
            assert anna.reliable.count(messages.next_map(burma)) == 1
            assert not host.rounds._leaving and SETTINGS != burma

    run_exchange(exchange)
