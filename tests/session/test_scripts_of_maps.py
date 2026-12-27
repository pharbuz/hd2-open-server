"""The scripts of real maps with objectives, as recorded on the original (2026-12-24, 2026-12-25)."""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from dataclasses import replace

import pytest

from conftest import GAME_DIR
from hd2server.gamefiles.game_map import GameFiles, MapModels, load_map
from hd2server.gamefiles.map_objects import load_objects
from hd2server.gamefiles.stands import Stand
from hd2server.session import charges, messages, world
from hd2server.session import host as gs
from hd2server.session.maps import playable
from hd2server.session.messages import ALLIES, DONE, FAILED, OPEN
from hd2server.session.settings import Style
from hd2server.session.solids import Solids
from hd2server.session.world import (
    FIRST_ENTITY,
    Charge,
    ChargeState,
    Gun,
)
from objective_games import (
    charge_map,
    let_pass,
    new_charge,
    new_objective,
    new_peer,
    playing,
    with_scripts,
)
from scripted_players import (
    SETTINGS,
    hosting,
    run_exchange,
)


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
@pytest.mark.parametrize("directory", ["czech1_obj", "africa1_obj", "africa3_obj", "africa4_obj"])
def test_charges_of_real_maps_destroy_what_their_scripts_hide(directory: str) -> None:
    """Each charge reaches what belongs to it, and only a radio has nothing to say about its charge."""

    async def exchange() -> None:
        with GameFiles(GAME_DIR) as files:
            models = MapModels(files, directory)
            points, walls = playable(load_objects(models), directory), load_map(models)
        async with hosting(style=Style.OBJECTIVES) as host:
            host.set_map(SETTINGS, points, walls=walls)
            for charge in points.world.things:
                if not isinstance(charge, Charge):
                    continue
                host._fight.clear()
                host._occupation.set_objectives([new_objective()] * 4)
                let_pass(host, 15)
                blast = charges.Explosive(charge.power, charge.radius)
                host._fight.blasts.explode(charge.position, blast, new_peer(0, ALLIES))
                used = host._fight.used
                assert len(used) == 1 or directory == "africa1_obj"  # The tanks stand together.
                let_pass(host, 15)
                is_hidden = host._fight.charges.state(charge.entity) == ChargeState.HIDDEN
                statuses = host._occupation._statuses  # type: ignore[attr-defined]
                assert is_hidden or statuses == [OPEN, DONE, OPEN, OPEN]

    run_exchange(exchange)


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
@pytest.mark.parametrize(
    ("directory", "tanks", "number", "later"),  # In tenths of a second.
    [
        ("africa1_obj", ("m_nadrz", "m_nadrz2", "m_nadrz3", "m_nadrz4", "m_nadrz5"), 1, 8),
        ("arctic3_obj", ("m_nadrz_", "m_nadrz_2", "m_nadrz_3", "m_nadrz_4"), 3, 11),
    ],
)
def test_the_last_tank_reaches_the_objective(
    directory: str, tanks: tuple[str, ...], number: int, later: int
) -> None:
    """The script of each sends a signal to another one, which looks at all; as recorded."""

    async def exchange() -> None:
        with GameFiles(GAME_DIR) as files:
            objects = load_objects(MapModels(files, directory))
        names = [actor.name.lower() for actor in objects.actors]
        entities = [FIRST_ENTITY + names.index(tank) for tank in tanks]
        async with hosting(style=Style.OBJECTIVES) as host:
            host.set_map(SETTINGS, playable(objects, directory))
            host._occupation.set_objectives([new_objective()] * 4)
            scripts = host._fight.charges
            statuses = host._occupation._statuses  # type: ignore[attr-defined]
            for _ in range(2):
                host._fight.clear()
                statuses[:] = [0] * 4
                let_pass(host, 10)  # Every script finds its things first.
                for entity in entities:
                    scripts.thing_destroyed(entity)
                    scripts.thing_destroyed(entity)
                    let_pass(host, later - 1)
                    assert statuses[number - 1] == 0
                    let_pass(host, 1)
                assert statuses[number - 1] == DONE

    run_exchange(exchange)


def test_documents_are_carried_to_a_place(monkeypatch: pytest.MonkeyPatch) -> None:
    """As recorded on Burma1: the Allies have them, then somebody is near with them."""
    papers = 254
    script = """Frame who; SaveGameValue(10, 0);
    Whenever near ((_FrameInRange(who) < 30) AND (_LoadGameValue(10))) { SetObjectiveStatus(2, 1); }
    Whenever has (_MP_IsItemInTeamInventory(1, 254, who))
    { SetObjectiveStatus(1, 1); SaveGameValue(10, 1); }"""
    points = with_scripts(charge_map(new_charge()), goal=script)
    points = replace(points, stands={"goal": Stand("goal", (50.0, 0.0, 0.0))})

    async def exchange() -> None:
        async with playing(monkeypatch, new_charge()) as (host, anna, bert):
            host.set_map(SETTINGS, points, objectives=(new_objective(),) * 3)
            allied, axis = host._peers[anna.number], host._peers[bert.number]
            occupation = host._occupation
            seen: list[list[int]] = []

            def look() -> None:
                let_pass(host, 20)
                seen.append(occupation._statuses[:2])  # type: ignore[attr-defined]

            axis.items[500], axis.position = papers, (50.0, 0.0, 0.0)
            look()
            del axis.items[500]
            allied.items[500], allied.position = papers, (81.0, 0.0, 0.0)
            allied.health = 1
            look()
            allied.position, allied.health = (79.0, 0.0, 0.0), 0
            look()
            allied.health = 1
            look()
            assert seen == [[OPEN, OPEN], [DONE, OPEN], [DONE, OPEN], [DONE, DONE]]

    run_exchange(exchange)


@pytest.mark.skipif(not (GAME_DIR / "Missions.dta").exists(), reason="game dir not present")
def test_a_script_destroys_a_thing() -> None:
    """The transformer of Arctic3, when its charge explodes; who joins later knows it too."""

    async def exchange() -> None:
        with GameFiles(GAME_DIR) as files:
            points = playable(load_objects(MapModels(files, "arctic3_obj")), "arctic3_obj")
        async with hosting(style=Style.OBJECTIVES) as host:
            host.set_map(SETTINGS, points)
            sent: list[bytes] = []
            host._fight.broadcast = sent.append  # type: ignore[assignment]
            charge = host._fight.charges._charges[63]
            for _ in range(2):  # Also in the next round, but only once in each.
                host._fight.clear()
                sent.clear()
                (thing,) = [it for it in host._fight.targets if it.bomb.index + FIRST_ENTITY == 68]
                x, y, z = thing.bomb.parts[0].middle
                ray = (x - 20, y, z), (1.0, 0.0, 0.0), 40.0
                solids = Solids(None, [thing])
                assert solids.struck(*ray)
                assert solids.first_surface(*ray)
                for _ in range(2):
                    host._fight.charges._change(charge, ChargeState.EXPLODED)
                    let_pass(host, 20)
                assert sent.count(messages.destroyed(68)) == 1
                assert 68 in host._fight.used
                assert thing.is_gone
                assert not solids.struck(*ray)
                assert solids.first_surface(*ray) is None

    run_exchange(exchange)


async def _script_plays(directory: str, exercise: _Exercise) -> None:
    with GameFiles(GAME_DIR, sabre=True) as files:
        objects = load_objects(MapModels(files, directory))
    names = [actor.name.lower() for actor in objects.actors]
    async with hosting(style=Style.OBJECTIVES) as host:
        host.set_map(SETTINGS, playable(objects, directory))
        host._occupation.set_objectives([new_objective()] * 3)
        sent: list[bytes] = []
        host._fight.broadcast = sent.append  # type: ignore[assignment]
        await exercise(host, sent, lambda name: FIRST_ENTITY + names.index(name))


type _Exercise = Callable[
    [gs.GameSessionHost, list[bytes], Callable[[str], int]], Coroutine[None, None, None]
]


_SABRE = pytest.mark.skipif(
    not (GAME_DIR / "SabreSquadron.dta").exists(), reason="no Sabre Squadron"
)


@_SABRE
def test_a_script_blows_up_a_gun() -> None:
    """Alps3, as recorded on 2026-12-25: two explosions, one after the other, then the gun."""

    async def exercise(
        host: gs.GameSessionHost, sent: list[bytes], entity: Callable[[str], int]
    ) -> None:
        scripts, gun = host._fight.charges, entity("la_pak_")
        blasts = [world.blast_goes_off(entity(name)) for name in ("dummy_expl_02", "dummy_expl01")]
        points = host._spawn_points
        assert points is not None

        def gun_now() -> Gun:
            things = scripts.now(points.world).things
            return next(t for t in things if isinstance(t, Gun) and t.entity == gun)

        charge = scripts._charges[entity("w_explosive_02")]
        for is_stopped in (False, True):
            sent.clear()
            let_pass(host, 20)
            assert not sent
            scripts._change(charge, ChargeState.EXPLODED)
            _until(host, lambda: bool(sent))
            assert blasts[0] in sent and messages.destroyed(entity("bedny")) in sent
            let_pass(host, 2)
            assert blasts[1] not in sent
            if is_stopped:
                host._fight.clear()  # The next round has begun meanwhile.
            let_pass(host, 1)
            assert (blasts[1] in sent) is not is_stopped
            let_pass(host, 1)
            assert (sent[-1] == world.gun_destroyed(gun)) is not is_stopped
            assert gun_now().is_destroyed is not is_stopped
            host._fight.clear()
            assert not gun_now().is_destroyed

    run_exchange(lambda: _script_plays("alps3_obj", exercise))


@_SABRE
@pytest.mark.parametrize("has_passed", [False, True])
def test_a_tank_reaches_places_or_is_lost(has_passed: bool) -> None:
    """Alps3, as recorded on 2026-12-25; the tank can still be lost at the end."""

    async def exercise(
        host: gs.GameSessionHost, sent: list[bytes], entity: Callable[[str], int]
    ) -> None:
        tank = entity("panzer")
        statuses = host._occupation._statuses  # type: ignore[attr-defined]
        points = host._spawn_points
        assert points is not None
        first = host._vehicles._cars[tank]
        for _ in range(2):
            host._fight.clear()
            host._vehicles.clear()
            cars = host._vehicles._cars
            statuses[:] = [OPEN] * 3
            let_pass(host, 20)
            assert statuses == [OPEN] * 3
            if has_passed:
                near, end = (
                    points.stands[n].position for n in ("dummy_zasrtank", "dummy_objective")
                )
                cars[tank] = replace(first, position=near)
                let_pass(host, 10)
                assert statuses == [OPEN, DONE, OPEN]
                cars[tank] = replace(first, position=end)
                let_pass(host, 10)
                assert statuses == [OPEN, DONE, DONE]
            host._fight.wrecks._wreck(cars[tank], None)
            if not has_passed:
                # As recorded: 0.4 s from the first one to the second, 0.2 s to the third.
                _until(host, lambda: FAILED in statuses)
                for passes, failed in ((3, 1), (1, 2), (1, 2), (1, 3)):
                    let_pass(host, passes)
                    assert statuses == [FAILED] * failed + [OPEN] * (3 - failed)
            let_pass(host, 20)
            # Recorded too: objective 3, reached at the end, is lost with the tank. That 2 is not
            # comes from the script of the map.
            assert statuses == [FAILED, DONE if has_passed else FAILED, FAILED]

    run_exchange(lambda: _script_plays("alps3_obj", exercise))


def _until(host: gs.GameSessionHost, has_come: Callable[[], bool]) -> None:
    """Let the scripts go on until something has come, which has to be within a second."""
    for _ in range(10):
        let_pass(host, 1)
        if has_come():
            return
    raise AssertionError("nothing came")
