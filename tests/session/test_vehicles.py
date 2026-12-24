"""Cars and mounted guns against what the original server did with scripted clients on 2026-12-23."""

from __future__ import annotations

from dataclasses import replace
from math import pi
from struct import pack

import pytest

from hd2server.bits import BitReader, BitWriter
from hd2server.gamefiles.cars import CarModel, read_seats
from hd2server.gamefiles.game_map import Node, Place
from hd2server.session import messages
from hd2server.session.maps import AFRICA1
from hd2server.session.peer import Peer
from hd2server.session.snapshot import (
    Form,
    Geometry,
    Vector,
    car_at_rest,
    parse_client_snapshot,
)
from hd2server.session.vehicles import Vehicles
from hd2server.session.world import Car, Gun, World, car_fuel

_TRUCK_SEATS = (
    (0, (-0.3684545, 1.0234299, 1.0647419)),
    (1, (0.4813154, 1.0234299, 1.0647419)),
    (2, (0.0144414, 1.4250959, -2.1690437)),
)
_TRUCK = CarModel(4, 50.0, 25.601772694290055, _TRUCK_SEATS, frozenset({2}))
_TIGER = CarModel(18, 450.0, 12.03239229939962, _TRUCK_SEATS, frozenset({1, 2}))
_GEOMETRY = AFRICA1.geometry
_WORLD = World(
    (
        Gun(41, 216, (0, 1), ((0, (6.3, 4.25, 71.4)),)),
        Car(130, _TRUCK, (68.0836, -0.57, -85.0092), (0, -1, 0), 1.602017, ((2, 209),)),
        Car(147, _TIGER, (109.2, -1.5, -70.6), (0, -1, 0), 1.602, ((3, 211), (4, 213))),
    ),
    first_start=200,
)


def _peers(count: int = 2) -> dict[int, Peer]:
    peers = {n: Peer(n, 1000 + n, b"Anna", "127.0.0.1", 0.0) for n in range(count)}
    for peer in peers.values():
        peer.health = 585
    return peers


def _vehicles(peers: dict[int, Peer]) -> tuple[Vehicles, list[bytes]]:
    sent: list[bytes] = []
    vehicles = Vehicles(peers, sent.append)
    vehicles.set_world(_WORLD)
    return vehicles, sent


def _get_in(entity: int, seat: int) -> messages.Riding:
    return messages.Riding(messages.GET_IN, entity, seat)


def test_messages_match_the_recordings() -> None:
    # What the clients sent and the server repeated.
    for raw, slot, report in (
        ("0d8031080200e009", 0, _get_in(130, 0)),
        ("2d8031080204e009", 1, _get_in(130, 1)),
        ("0d8051080200e009", 0, messages.Riding(messages.GET_OUT, 130, 0)),
        ("2d8051000000e009", 1, messages.Riding(messages.GET_OUT, 0, 0)),
        ("2d8041080208e009", 1, messages.Riding(messages.CHANGE_SEAT, 130, 2)),
    ):
        assert messages.parse_reports(bytes.fromhex(raw), slot) == (report,)
        assert messages.rode(slot, report).hex() == raw
    assert car_fuel(130, 50.0).hex() == "4d107d1498"
    assert car_fuel(147, 450.0).hex() == "6d1255b898"


def test_who_sits_where() -> None:
    peers = _peers()
    vehicles, sent = _vehicles(peers)
    anna, bert = peers[0], peers[1]
    vehicles.act(anna, _get_in(130, 9))  # There is no such seat,
    vehicles.act(anna, _get_in(131, 0))  # nor such a car.
    vehicles.act(anna, messages.Riding(messages.GET_OUT, 130, 0))
    assert (sent, anna.seat) == ([], None)
    vehicles.act(anna, _get_in(130, 0))
    assert sent == [messages.rode(0, _get_in(130, 0)), car_fuel(130, 50.0)]
    # As in the original server's roster, within its steps.
    assert anna.position == pytest.approx((69.1565, 0.454581, -84.6728), abs=0.006)
    sent.clear()
    vehicles.act(bert, _get_in(130, 0))  # Taken.
    assert (sent, bert.seat) == ([], None)
    vehicles.act(bert, _get_in(130, 1))
    assert bert.position == pytest.approx((69.13, 0.456, -85.5221), abs=0.006)
    vehicles.act(bert, _get_in(41, 0))  # Straight behind a gun, which has no fuel.
    assert bert.position == (6.3, 4.25, 71.4)
    assert sent[2:] == [messages.rode(1, _get_in(41, 0))]
    change = messages.Riding(messages.CHANGE_SEAT, 130, 2)
    vehicles.act(bert, change)  # Not in this car.
    vehicles.act(anna, change)  # Only shown.
    assert sent[3:] == [messages.rode(0, change)]
    assert anna.seat == (130, 0)
    vehicles.act(anna, messages.Riding(messages.GET_OUT, 0, 0))
    vehicles.act(bert, messages.Riding(messages.GET_OUT, 999, 0))  # Clients may not know it.
    assert (anna.seat, bert.seat) == (None, None)
    assert sent[4:] == [
        messages.rode(0, messages.Riding(messages.GET_OUT, 0, 0)),
        messages.rode(1, messages.Riding(messages.GET_OUT, 41, 0)),
    ]
    anna.laying = 7
    vehicles.act(anna, _get_in(41, 0))
    assert anna.laying is None  # The mine stays in the hands.
    # Others learn neither another car nor a number that means nothing.
    vehicles.act(anna, messages.Riding(messages.GET_OUT, 130, 255))
    assert sent[-1] == messages.rode(0, messages.Riding(messages.GET_OUT, 41, 0))
    vehicles.act(anna, _get_in(41, 0))
    vehicles.act(anna, messages.Riding(messages.GET_OUT, 0xFFFF, 0))  # What the game sends.
    assert anna.seat is None
    assert sent[-1] == messages.rode(0, messages.Riding(messages.GET_OUT, 0xFFFF, 0))


def _state(
    entity: int,
    *,
    place: Vector | None = None,
    step: tuple[int, int] | None = None,
    turn: tuple[int, int, int] | None = None,
    shot: int | None = None,
    engine: bool = False,
    geometry: Geometry = _GEOMETRY,
) -> bytes:
    writer = BitWriter()
    writer.add(1 | entity << 1, 10)
    moves = place is not None or step is not None or turn is not None
    writer.add(int(moves), 1)
    if moves:
        writer.add(int(place is not None or step is not None), 1)
        if step is not None:
            writer.add(1, 1)
            for value, width in ((step[0], 9), (0, 1), (step[1], 9)):
                writer.add(value, width)
        elif place is not None:
            writer.add(0, 1)
            geometry.write(writer, *geometry.quantize(place))
        writer.add(0, 1)
        writer.add(int(turn is not None), 1)
        if turn is not None:
            for value, width in ((0, 1), (turn[0], 10), (1, 1), (turn[1], 10), (turn[2], 10)):
                writer.add(value, width)
        writer.add(1, 2)
    writer.add(int(shot is not None), 1)
    if shot is not None:
        writer.add(shot << 3, 8)
        writer.add(int.from_bytes(pack("<3f", 1, 0, 0), "little"), 96)
        geometry.write(writer, *geometry.quantize((0.0, 5.0, 0.0)))
        writer.add(4, 3)
    if entity != 41:
        writer.add(0b11 if engine else 0, 2 if engine else 1)
        if engine:
            for value, width in ((4, 3), (4, 3), (2, 4), (31, 6), (120, 8)):
                writer.add(value, width)
    writer.add(511, 9)
    return writer.to_bytes()


def test_driver_moves_the_car_and_everybody_in_it() -> None:
    peers = _peers()
    vehicles, _ = _vehicles(peers)
    vehicles.act(peers[0], _get_in(130, 0))
    vehicles.act(peers[1], _get_in(130, 1))
    body = _state(130, place=(70.0, -0.57, -85.0), turn=(511, 767, 511), engine=True)
    _, state = parse_client_snapshot(body, 0, _GEOMETRY, vehicles.form(peers[0]))
    assert state is not None
    # What the others get differs only in the bit for the direction.
    value = int.from_bytes(body, "little") >> 10 & (1 << state.width) - 1
    assert state.bits == value
    vehicles.follow(state)
    # The engine's client moves 0.5 m in one state [CONFIRMED: experiment].
    body = _state(130, step=(355, 255))
    _, state = parse_client_snapshot(body, 0, _GEOMETRY, vehicles.form(peers[0]))
    assert state is not None
    vehicles.follow(state)
    car = next(t for t in vehicles.now(_WORLD).things if t.entity == 130)
    assert isinstance(car, Car)
    assert car.position == pytest.approx((70.5, -0.57, -85.0), abs=0.01)
    assert car.axis == pytest.approx((0, 1, 0), abs=0.01)
    assert abs(car.angle) < 0.01
    # The car looks along z now.
    assert peers[1].position == pytest.approx((70.98, 0.45, -83.94), abs=0.02)
    vehicles.clear()
    assert vehicles.now(_WORLD) == _WORLD


def test_only_the_driver_moves_the_car() -> None:
    peers = _peers()
    vehicles, _ = _vehicles(peers)
    body = _state(130, place=(70.0, -0.57, -85.0), engine=True)
    with pytest.raises(ValueError, match="own player and car"):
        parse_client_snapshot(body, 0, _GEOMETRY, vehicles.form(peers[0]))
    vehicles.act(peers[0], _get_in(130, 1))
    _, state = parse_client_snapshot(body, 0, _GEOMETRY, vehicles.form(peers[0]))
    assert state is not None
    assert (state.bits, state.width, state.position) == (0, 3, None)


def test_shots_belong_to_the_seat() -> None:
    peers = _peers(1)
    vehicles, _ = _vehicles(peers)
    for entity, seat, barrel, ammunition in (
        (41, 0, 0, 216),
        (130, 2, 2, 209),
        (147, 1, 1, 211),
        (147, 2, 2, 213),
    ):
        vehicles.act(peers[0], _get_in(entity, seat))
        form = vehicles.form(peers[0])
        _, state = parse_client_snapshot(_state(entity, shot=barrel), 0, _GEOMETRY, form)
        assert state is not None
        assert len(state.shots) == 1
        assert vehicles.ammunition(state) == ammunition
        # The others are told of the shot, but not where it goes.
        reader = BitReader(state.bits.to_bytes(4, "little"))
        fields = [reader.take(width) for width in (1, 1, 3, 3, 2, 3)]
        assert fields == [0, 1, 0, barrel, 0, 4]
        with pytest.raises(ValueError, match="somebody else's gun"):
            parse_client_snapshot(_state(entity, shot=barrel + 1), 0, _GEOMETRY, form)
    for entity, seat in ((130, 1), (147, 0)):  # No gun there.
        vehicles.act(peers[0], _get_in(entity, seat))
        form = vehicles.form(peers[0])
        with pytest.raises(ValueError, match="somebody else's gun"):
            parse_client_snapshot(_state(entity, shot=seat), 0, _GEOMETRY, form)


def _gun_events(*fields: tuple[int, int]) -> bytes:
    writer = BitWriter()
    for value, width in ((1, 1), (41, 9), (0, 1), (1, 1), *fields, (4, 3), (511, 9)):
        writer.add(value, width)
    return writer.to_bytes()


def test_events_of_guns() -> None:
    gun = Form(41, 0, frozenset(), barrels=frozenset({0}))
    stop, value = ((1, 3), (0, 3)), ((2, 3), (0, 3), (99, 10))
    state = parse_client_snapshot(_gun_events(*stop, *value), 0, _GEOMETRY, gun)[1]
    assert state is not None
    assert state.shots == ()
    for body, message in (
        (_gun_events((1, 3), (7, 3)), "no such gun"),
        (_gun_events((2, 3), (7, 3), (99, 10)), "no such gun"),
        (_gun_events((5, 3)), "unknown event"),
    ):
        with pytest.raises(ValueError, match=message):
            parse_client_snapshot(body, 0, _GEOMETRY, gun)
    writer = BitWriter()
    writer.add(0, 8)
    writer.add(int.from_bytes(pack("<3f", 1, 0, 0), "little"), 96)
    _GEOMETRY.write(writer, *_GEOMETRY.quantize((0.0, 5.0, 0.0)))
    shot = (writer.value, writer.width)
    state = parse_client_snapshot(_gun_events(shot, shot), 0, _GEOMETRY, gun)[1]
    assert state is not None
    assert len(state.shots) == 2


def test_broken_states_are_refused() -> None:
    form = Form(130, 0, frozenset({2}), _TRUCK.top_speed, _TRUCK.wheels, is_driver=True)
    whole = _state(130, place=(70.0, -0.57, -85.0), engine=True)
    for size in range(1, len(whole) - 1):
        with pytest.raises(ValueError, match="snapshot"):
            parse_client_snapshot(whole[:size], 0, _GEOMETRY, form)
    gun = Form(41, 0, frozenset({0}))
    with pytest.raises(ValueError, match="does not move"):
        parse_client_snapshot(_state(41, turn=(1, 1, 1)), 0, _GEOMETRY, gun)
    for number, fits in ((0, True), (0xFFFF, True), (7, False)):
        value = 1 | 41 << 1 | 1 << 11 | 3 << 12 | number << 15 | 50 << 31 | 4 << 39 | 511 << 42
        body = value.to_bytes(7, "little")
        if fits:
            assert parse_client_snapshot(body, 0, _GEOMETRY, gun)[1] is not None
        else:
            with pytest.raises(ValueError, match="magazine"):
                parse_client_snapshot(body, 0, _GEOMETRY, gun)


def test_the_tank_holds_what_its_drivers_left() -> None:
    peers = _peers()
    vehicles, sent = _vehicles(peers)
    left = messages.FuelLeft(130, 40.0)
    vehicles.use_fuel(peers[0], left)  # Has never driven it.
    vehicles.act(peers[0], _get_in(130, 0))
    vehicles.act(peers[0], messages.Riding(messages.GET_OUT, 130, 0))
    vehicles.act(peers[1], _get_in(130, 1))
    sent.clear()
    vehicles.use_fuel(peers[1], left)  # Only a passenger.
    vehicles.use_fuel(peers[0], messages.FuelLeft(200, 1.0))  # No car.
    assert sent == []
    vehicles.act(peers[1], messages.Riding(messages.GET_OUT, 130, 0))
    vehicles.act(peers[1], _get_in(130, 0))  # Quicker than the report.
    sent.clear()
    vehicles.use_fuel(peers[0], left)
    vehicles.use_fuel(peers[1], messages.FuelLeft(130, 45.0))  # Nobody can fill it.
    assert sent == [car_fuel(130, 40.0)] * 2
    vehicles.act(peers[0], _get_in(130, 0))
    assert sent[-1] == car_fuel(130, 40.0)
    writer = BitWriter()
    now = vehicles.car(130)
    assert now is not None
    now.write(writer, ())
    assert writer.value >> writer.width - 16 == int(40 * 65535 / 5000)
    vehicles.clear()  # A new round fills it.
    now = vehicles.car(130)
    assert now is not None and now.fuel == 50.0


def test_parked_cars_stay_where_they_were_left() -> None:
    peers = _peers()
    vehicles, _ = _vehicles(peers)
    axis = 0.0, -1.0, 0.0
    at_first = car_at_rest(130, (68.0836, -0.57, -85.0092), axis, 1.602017, _GEOMETRY)
    # The original server says it also of cars that never moved.
    untouched, tank = vehicles.poses(10.0, _GEOMETRY)
    assert untouched == at_first
    vehicles.act(peers[0], _get_in(130, 0))
    body = _state(130, place=(70.0, -0.57, -85.0))
    state = parse_client_snapshot(body, 0, _GEOMETRY, vehicles.form(peers[0]))[1]
    assert state is not None
    vehicles.follow(state)
    assert list(vehicles.poses(20.0, _GEOMETRY)) == [tank]  # Somebody drives the other.
    vehicles.act(peers[0], messages.Riding(messages.GET_OUT, 130, 0))
    pose, _ = vehicles.poses(30.0, _GEOMETRY)
    assert list(vehicles.poses(30.5, _GEOMETRY)) == []
    expected = car_at_rest(130, (70.0, -0.57, -85.0), axis, 1.602017, _GEOMETRY)
    assert len(pose) == len(expected)
    reader = BitReader(pose)
    assert [reader.take(width) for width in (1, 9, 3)] == [0, 130, 0b011]
    vehicles.clear()  # A new round: it is back.
    assert list(vehicles.poses(40.0, _GEOMETRY)) == [at_first, tank]


def test_large_angles_are_sent_from_minus_to_plus_half_a_turn() -> None:
    peers = _peers(1)
    vehicles, _ = _vehicles(peers)
    truck = _WORLD.things[1]
    assert isinstance(truck, Car)
    turned = replace(truck, angle=1.602017 + 2 * pi)
    vehicles.set_world(replace(_WORLD, things=(turned,)))
    axis = 0.0, -1.0, 0.0
    assert list(vehicles.poses(1.0, _GEOMETRY)) == [
        car_at_rest(130, turned.position, axis, 1.602017, _GEOMETRY)
    ]


def test_seats_are_read_from_the_model() -> None:
    def node(name: str, parent: int, position: Vector) -> Node:
        return Node(name, parent, Place(position, (0, 0, 0, 1), (1, 1, 1)), ())

    nodes = (
        node("BODY", 0, (0, 1, 0)),
        node("SEAT01", 1, (1, 0, 0)),
        node("HORT02", 1, (0, 0, 5)),
        node("seat02", 3, (0, 1, 0)),
        node("SEATS", 1, (0, 0, 0)),
        node("SEAT03", 6, (0, 0, 0)),  # Its own parent.
    )
    assert read_seats(nodes) == ((1, (1, 1, 0)), (2, (0, 2, 5)), (3, (0, 0, 0)))


def test_car_that_was_driven_off_the_map_is_shown_at_its_edge() -> None:
    peers = _peers(1)
    vehicles, _ = _vehicles(peers)
    vehicles.act(peers[0], _get_in(130, 0))
    body = _state(130, step=(511, 255))
    state = parse_client_snapshot(body, 0, _GEOMETRY, vehicles.form(peers[0]))[1]
    assert state is not None
    for _ in range(1000):
        vehicles.follow(state)
    del peers[0]  # The driver leaves the game.
    pose, _ = vehicles.poses(10.0, _GEOMETRY)
    reader = BitReader(pose)
    reader.take(13)
    assert reader.take(_GEOMETRY.widths[0]) == (1 << _GEOMETRY.widths[0]) - 1
