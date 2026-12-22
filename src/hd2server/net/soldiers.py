"""What the original server knows about the soldiers a player can choose.

[CONFIRMED: experiment, 2026-12-22] Scripted clients asked the original server for every soldier
number from 0 to 122. Its answers differ only in these 66 bits, and the first ten of them are the
health: a shot in the leg left each soldier with exactly that number minus the damage. The other
56 bits are the abilities that the client shows (strength, stamina, shooting, ...); their exact
fields are [UNKNOWN] and copied as recorded.
"""

from __future__ import annotations

SOLDIER_BITS = 66
_HEALTH_BITS = 10

# By the soldier's number in the equipment choice.
_SOLDIERS = (
    0x230F4B425E12B2E03,
    0x08A39F063D532B649,
    0x058A6CF27DD331221,
    0x15D546F236232922B,
    0x0B0A68CA959368258,
    0x0D0A6B2E1D130FE85,
    0x10303306255331A3A,
    0x053A751A7552E8A21,
    0x1C0A791A45E2AF23F,
    0x090A59423D234C27B,
    0x09BC4EF235A2CDE53,
    0x18197F420E32B4230,
    0x259E3EDE4D53C725D,
    0x07B788DE56432C617,
    0x060CA1423E22D3A1C,
    0x16AB62CA45A44663F,
    0x1094552DEE03F3644,
    0x190A8EF2ADF386A08,
    0x0F329B420D02B0226,
    0x1192731A55A32CA44,
    0x141E336AB5A3C7E62,
    0x0A0A6ECA9D7407635,
    0x0BD27CF1F50329E67,
    0x14C160DDFDB42A23A,
    0x1E0A97066E12AE226,
    0x13168B2E4E431060D,
    0x068A5D067542F2230,
    0x1BA7930635C3AA612,
    0x0E21431A2DA32D26C,
    0x0CA338F215638EE76,
    0x07B788DE55032C617,
    0x1E0A97066D02AE226,
    0x053A751A7552E8A21,
    0x058A6CF27D8331221,
    0x150A3D0665A3CB24E,
    0x068A5D067502F2230,
    0x0CA338F215A38EE76,
    0x090A59423D034C27B,
    0x230F4B425D52B2E03,
    0x15D546F235932922B,
    0x1C0A794245A2AF23F,
    0x190A8EF2AD5386A08,
    0x060CA1423D02D3A1C,
    0x1192731A55032CA44,
    0x0E21431A2D532D26C,
    0x14C160DDFD542A23A,
    0x08A39F063DA32B649,
    0x18197F420D52B4230,
    0x0A0A6ECA9D5407635,
    0x13168B2E4D631060D,
    0x1BA793063553AA612,
    0x259E3EDE4D83C725D,
    0x0D0A6B2E1D430FE85,
    0x1094552DED53F3644,
    0x0B0A68CA950368258,
    0x0BD27CF1F5F329E67,
    0x10303306250331A3A,
    0x09BC4EF23502CDE53,
    0x0F329B420DA2B0226,
    0x16AB62CA44B44663F,
    0x01C22829950288E58,
    0x031E5079E50517E58,
    0x193214B6DD03C65F4,
    0x0A465142AC6510658,
    0x03E034FD7CB38ADC2,
)
_OTHER = 0x0A1E6542850A14320  # The answer for every number from 65 to 122.


def record(soldier: int) -> int:
    """Return the bits that describe the soldier in the spawn records."""
    return _SOLDIERS[soldier] if soldier < len(_SOLDIERS) else _OTHER


def health(soldier: int) -> int:
    """Return the soldier's full health."""
    return record(soldier) & (1 << _HEALTH_BITS) - 1
