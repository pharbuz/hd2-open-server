"""The map that the server offers without the operator's ``mpmaplist.txt``: Africa1, deathmatch.

The numbers are those of the item table of the game (docs/reverse-engineering.md, 10.2) and give
the same settings as the entry in the shipped map list.
"""

from __future__ import annotations

from hd2server.gamefiles.maplist import AllowedItems, Item, Map

_COMPASS = 9
_FIREARMS = (*range(_COMPASS), *range(10, 27), 28, 29, 31)
# Those with ten magazines or clips; the others have twenty.
_SCARCE = {
    0: "Parabellum P08",
    1: "Enfield .38",
    3: "Taisho 14",
    5: "Tokarev",
    23: "Side by Side",
}
_EQUIPMENT = {
    53: 1,  # Large medical kit
    54: 5,  # Medical kit
    56: 1,  # German knife
    57: 1,  # Commando knife
    60: 5,  # Grenade No. 69
    61: 5,  # Stick grenade 39
    62: 5,  # Grenade No. 36
    63: 5,  # Grenade type 97
    70: 2,  # Anti-personnel mine
    97: 1,  # German bag
    99: 1,  # Binoculars
}
_UNIFORMS = (
    114,  # United States
    *(119, 124),  # Great Britain
    *(139, 140, 141, 143),  # Germany
    157,  # Italy
)
_BRITISH_BAG = 228
_ROLES = ("gunner", "sniper", "rifleman", "heavy gunner", "assault gunner")

AFRICA1 = Map(
    name="Africa1",
    directory="Africa1_mp",
    allowed_items=AllowedItems(
        "0.1",
        tuple(
            sorted(
                (
                    *(Item(number, 1, 10 if number in _SCARCE else 20) for number in _FIREARMS),
                    Item(_COMPASS, 1, None),
                    *(Item(number, count, None) for number, count in _EQUIPMENT.items()),
                    *(Item(number, 1, 1) for number in _UNIFORMS),
                    Item(_BRITISH_BAG, 1, None),
                ),
                key=lambda item: item.item_id,
            )
        ),
    ),
    allowed_presets=tuple(f"{side} {role}" for role in _ROLES for side in ("Allied", "Axis")),
    balanced=None,
    objectives=(),
    aircraft_attack=None,
)
