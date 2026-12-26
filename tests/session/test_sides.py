"""Sides of the players, as recorded on the original server (``docs/reference/sides.md``)."""

from __future__ import annotations

from time import monotonic

import pytest

from hd2server.session import messages
from hd2server.session.messages import ALLIES, AXIS
from hd2server.session.peer import Peer
from hd2server.session.reports import AUTO_TEAM
from hd2server.session.sides import Sides
from scripted_players import duel, hosting, run_exchange

_EQUAL, _MORE_ALLIES = (50, 50), (60, 40)
_LETTERS = {"0": AXIS, "1": ALLIES, "-": None}


def _sides(teams: str, balanced: tuple[int, int] | None) -> Sides:
    peers = {
        slot: Peer(slot, 1000 + slot, b"Test", "127.0.0.1", 0.0, team=_LETTERS[team])
        for slot, team in enumerate(teams)
    }
    sides = Sides(peers)
    sides.set_shares(balanced)
    sides.are_evened = True
    return sides


def _evened(teams: str, balanced: tuple[int, int] | None, *, rule: bool = True) -> str:
    sides = _sides(teams, balanced)
    sides.are_evened = rule
    sides.even_out()
    names = {team: letter for letter, team in _LETTERS.items()}
    return "".join(names[peer.team] for peer in sides._peers.values())


@pytest.mark.parametrize("balanced", [_EQUAL, _MORE_ALLIES])
@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("0000", "0011"),
        ("1111", "1100"),
        ("0100", "0100"),
        ("1011", "1011"),
        ("00000", "00111"),
        ("11111", "11100"),
        ("01000", "01011"),
        ("10111", "10111"),
        ("000000", "000111"),
        ("111111", "111000"),
        ("000100", "000111"),
        ("101000", "101000"),
        ("111011", "111000"),
    ],
)
def test_the_last_players_change_sides(before: str, after: str, balanced: tuple[int, int]) -> None:
    """Recorded on Arctic3 (50/50) and Africa1 (60/40)."""
    assert _evened(before, balanced) == after
    assert _evened(before, balanced, rule=False) == before


@pytest.mark.parametrize(
    ("before", "after"),
    [("00000-", "00011-"), ("11111-", "11000-"), ("00001-", "00001-")],
)
def test_who_chose_nothing_counts_but_stays_without_a_side(before: str, after: str) -> None:
    """Recorded on Africa1."""
    assert _evened(before, _MORE_ALLIES) == after


@pytest.mark.parametrize(
    ("before", "after"),
    [("0000", "1111"), ("1111", "1111"), ("0011", "1111"), ("0111", "0111"), ("00011", "11111")],
)
def test_without_shares_everybody_goes_to_the_allies(before: str, after: str) -> None:
    """Recorded in a deathmatch on Arctic1, after ``autoteambalance 1``."""
    assert _evened(before, None) == after


@pytest.mark.parametrize(
    ("teams", "slot", "wanted", "gets"),
    [
        ("00111", 4, AXIS, AXIS),
        ("01111", 4, AXIS, None),
        ("01111", 0, ALLIES, None),
        ("00011", 4, AXIS, None),
        ("00001", 4, AXIS, None),
        ("00111", 2, AXIS, AXIS),
        ("00011", 0, ALLIES, None),
        ("00001", 0, ALLIES, ALLIES),
        ("11111", 4, AXIS, None),
        ("00000", 4, ALLIES, None),
        ("01111", 0, AUTO_TEAM, AXIS),
        ("00111", 0, AUTO_TEAM, AXIS),
        ("00111", 4, AUTO_TEAM, AXIS),
        ("00011", 4, AUTO_TEAM, ALLIES),
        ("00011", 0, AUTO_TEAM, ALLIES),
    ],
)
def test_choices_with_shares(teams: str, slot: int, wanted: int, gets: int | None) -> None:
    """Recorded on Africa1. The automatic choice counts the player on the side before."""
    sides = _sides(teams, _MORE_ALLIES)
    assert sides.side_for(sides._peers[slot], wanted) == gets


def test_choices_with_equal_shares() -> None:
    """[CONFIRMED: experiment] 1:0 and 2:1 are allowed, 2:0 and 3:1 are not."""
    for teams, wanted, gets in (
        ("-", ALLIES, ALLIES),
        ("10-", ALLIES, ALLIES),
        ("1-", ALLIES, None),
        ("110-", ALLIES, None),
        ("110-", AXIS, AXIS),
        ("1111-", AXIS, None),  # The difference counts, not who is more [static].
    ):
        sides = _sides(teams, _EQUAL)
        peer = sides._peers[len(teams) - 1]
        assert sides.side_for(peer, wanted) == gets
        sides.are_evened = False
        assert sides.side_for(peer, wanted) == wanted


def test_a_map_list_with_nothing_for_the_axis_refuses_every_side() -> None:
    sides = _sides("0-", (100, 0))
    assert sides.side_for(sides._peers[1], ALLIES) is None
    assert sides.side_for(sides._peers[1], AUTO_TEAM) == ALLIES


def test_everybody_hears_the_sides_when_the_map_begins_again() -> None:
    async def exchange() -> None:
        async with hosting() as host:
            anna, bert = await duel(host)
            await bert.settle()
            host._sides.are_evened = True
            for peer in host._peers.values():
                peer.team = AXIS
            assert host.rounds.restart(monotonic())
            for client in (anna, bert):
                await client.wait_for(12)
                assert messages.teams([(0, ALLIES), (1, ALLIES)]) in client.reliable

    run_exchange(exchange)
