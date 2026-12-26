"""What the original server knows about the soldiers a player can choose.

[CONFIRMED: experiment, 2026-12-22] Scripted clients asked the original server for every soldier
number from 0 to 122. Its answers differ only in the health and in eight abilities. The first ten
bits are the health: a shot in the leg left each soldier with exactly that number minus the damage. The
abilities follow. Six have the names under which the client shows the same numbers (soldiers 0, 1
and 13). The program names two more, reactions and morale; morale is the one that grows with
experience like the skills [CONFIRMED: static].

The numbers are those of ``tables\\HumanStore.def``, which the server reads from the game copy. The table
here is for a server without the game's files.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import NamedTuple

from hd2server.bits import BitWriter
from hd2server.gamefiles.human_store import Person

_HEALTH_BITS, _ABILITY_BITS = 10, 7


class Soldier(NamedTuple):
    """A soldier's health and abilities (0-100) in the order of the spawn record."""

    health: int
    stamina: int
    strength: int
    reactions: int
    shooting: int
    morale: int
    stealth: int
    first_aid: int
    lock_picking: int


# Three more numbers, which the program sets to the same for every soldier. [UNKNOWN]
_COMMON_ABILITIES = (50, 80, 0)

# By the soldier's number in the equipment choice; without Sabre Squadron.
MEASURED = (
    Soldier(515, 75, 21, 97, 75, 80, 37, 15, 70),
    Soldier(585, 45, 25, 85, 71, 65, 79, 35, 17),
    Soldier(545, 68, 25, 93, 79, 60, 54, 10, 11),
    Soldier(555, 36, 25, 98, 70, 60, 35, 85, 43),
    Soldier(600, 32, 27, 89, 82, 50, 52, 10, 22),
    Soldier(645, 63, 24, 81, 67, 75, 53, 10, 26),
    Soldier(570, 70, 25, 85, 68, 65, 25, 48, 32),
    Soldier(545, 34, 23, 85, 78, 70, 58, 58, 10),
    Soldier(575, 60, 21, 94, 72, 70, 60, 10, 56),
    Soldier(635, 48, 26, 82, 71, 80, 44, 10, 18),
    Soldier(595, 55, 22, 90, 70, 60, 39, 60, 19),
    Soldier(560, 80, 21, 99, 65, 80, 63, 25, 48),
    Soldier(605, 28, 30, 85, 73, 55, 31, 30, 75),
    Soldier(535, 49, 25, 100, 74, 55, 68, 55, 15),
    Soldier(540, 78, 22, 98, 71, 80, 80, 12, 12),
    Soldier(575, 25, 34, 90, 72, 50, 49, 43, 45),
    Soldier(580, 77, 31, 96, 61, 75, 42, 20, 33),
    Soldier(520, 26, 28, 95, 85, 60, 71, 10, 50),
    Soldier(550, 64, 21, 80, 65, 80, 77, 50, 30),
    Soldier(580, 50, 25, 90, 74, 70, 57, 18, 35),
    Soldier(610, 31, 30, 90, 86, 90, 25, 30, 40),
    Soldier(565, 29, 32, 87, 83, 50, 55, 10, 20),
    Soldier(615, 39, 25, 80, 62, 60, 62, 82, 23),
    Soldier(570, 40, 33, 91, 63, 55, 48, 65, 41),
    Soldier(550, 56, 21, 97, 77, 65, 75, 10, 60),
    Soldier(525, 65, 24, 100, 73, 75, 69, 22, 38),
    Soldier(560, 72, 23, 84, 78, 65, 46, 10, 13),
    Soldier(530, 41, 29, 92, 70, 65, 73, 39, 55),
    Soldier(620, 52, 25, 90, 69, 70, 33, 33, 28),
    Soldier(630, 59, 28, 86, 66, 60, 28, 35, 25),
    Soldier(535, 49, 25, 80, 74, 55, 68, 55, 15),
    Soldier(550, 56, 21, 80, 77, 65, 75, 10, 60),
    Soldier(545, 34, 23, 85, 78, 70, 58, 58, 10),
    Soldier(545, 68, 25, 88, 79, 60, 54, 10, 11),
    Soldier(590, 44, 30, 90, 76, 65, 30, 10, 42),
    Soldier(560, 72, 23, 80, 78, 65, 46, 10, 13),
    Soldier(630, 59, 28, 90, 66, 60, 28, 35, 25),
    Soldier(635, 48, 26, 80, 71, 80, 44, 10, 18),
    Soldier(515, 75, 21, 85, 75, 80, 37, 15, 70),
    Soldier(555, 36, 25, 89, 70, 60, 35, 85, 43),
    Soldier(575, 60, 21, 90, 72, 80, 60, 10, 56),
    Soldier(520, 26, 28, 85, 85, 60, 71, 10, 50),
    Soldier(540, 78, 22, 80, 71, 80, 80, 12, 12),
    Soldier(580, 50, 25, 80, 74, 70, 57, 18, 35),
    Soldier(620, 52, 25, 85, 69, 70, 33, 33, 28),
    Soldier(570, 40, 33, 85, 63, 55, 48, 65, 41),
    Soldier(585, 45, 25, 90, 71, 65, 79, 35, 17),
    Soldier(560, 80, 21, 85, 65, 80, 63, 25, 48),
    Soldier(565, 29, 32, 85, 83, 50, 55, 10, 20),
    Soldier(525, 65, 24, 86, 73, 75, 69, 22, 38),
    Soldier(530, 41, 29, 85, 70, 65, 73, 39, 55),
    Soldier(605, 28, 30, 88, 73, 55, 31, 30, 75),
    Soldier(645, 63, 24, 84, 67, 75, 53, 10, 26),
    Soldier(580, 77, 31, 85, 61, 75, 42, 20, 33),
    Soldier(600, 32, 27, 80, 82, 50, 52, 10, 22),
    Soldier(615, 39, 25, 95, 62, 60, 62, 82, 23),
    Soldier(570, 70, 25, 80, 68, 65, 25, 48, 32),
    Soldier(595, 55, 22, 80, 70, 60, 39, 60, 19),
    Soldier(550, 64, 21, 90, 65, 80, 77, 50, 30),
    Soldier(575, 25, 34, 75, 72, 50, 49, 43, 45),
    Soldier(600, 35, 20, 80, 50, 10, 20, 66, 3),
    Soldier(600, 95, 40, 80, 60, 30, 40, 30, 6),
    Soldier(500, 25, 30, 80, 91, 45, 10, 50, 50),
    Soldier(600, 65, 40, 70, 85, 80, 40, 70, 20),
    Soldier(450, 43, 28, 75, 47, 63, 26, 96, 7),
)
# The answer for a number that is not in the table: 65 to 122, and 73, 74 and 122 with Sabre Squadron.
OTHER = Soldier(800, 80, 80, 80, 80, 80, 50, 30, 20)


def soldier(number: int, table: Sequence[Soldier] = MEASURED) -> Soldier:
    return table[number] if number < len(table) else OTHER


def from_people(people: Iterable[Person]) -> tuple[Soldier, ...]:
    return tuple(Soldier(person.health, *person.abilities) for person in people)


def write(writer: BitWriter, who: Soldier) -> None:
    """Write the soldier's health and abilities as in the spawn records."""
    health, *abilities = who
    writer.add(health, _HEALTH_BITS)
    for ability in (*abilities, *_COMMON_ABILITIES):
        writer.add(ability, _ABILITY_BITS)
