"""Tests for starting and stopping cook profiles.

The expected bytes come from GMG's own Android apps. No grill has been sent
these commands, so the tests prove the format matches GMG's, not that a grill
accepts it. Replies here are invented.
"""

from __future__ import annotations

import pytest

from gmg_local import (
    PROFILE_END_KEEP_WARM,
    PROFILE_END_TURN_OFF,
    GmgError,
    Grill,
    ProfileStep,
    build_profile_command,
    validate_profile,
)
from gmg_local.const import CODE_STATUS

#: GMG's legacy app's built-in "Pulled Pork" profile, and what the app sends.
PULLED_PORK = (
    1,
    [
        ProfileStep(grill_temp=380, minutes=30),
        ProfileStep(grill_temp=380, minutes=32),
        ProfileStep(grill_temp=215, food_temp=193),
    ],
    PROFILE_END_KEEP_WARM,
)
PULLED_PORK_COMMAND = b"US01030003038000000032380000100002151931!"

STEP = ProfileStep(grill_temp=225, minutes=60)


# --- the builder ----------------------------------------------------------


def test_pulled_pork_matches_gmgs_app_exactly():
    assert build_profile_command(*PULLED_PORK) == PULLED_PORK_COMMAND


@pytest.mark.parametrize(
    "args,expected",
    [
        (
            (0, [ProfileStep(150, minutes=0)], PROFILE_END_TURN_OFF),
            b"US0001000001500000!",
        ),
        (
            (99, [ProfileStep(500, minutes=1499)] * 6, PROFILE_END_KEEP_WARM),
            b"US9906" + b"01499500000" * 6 + b"1!",
        ),
        (
            (7, [ProfileStep(225, food_temp=100)], PROFILE_END_TURN_OFF),
            b"US0701100002251000!",
        ),
        (
            (7, [ProfileStep(225, food_temp=250)], PROFILE_END_TURN_OFF),
            b"US0701100002252500!",
        ),
        # A food target of 0 is still a food-probe step, not a time step.
        (
            (7, [ProfileStep(225, food_temp=0)], PROFILE_END_TURN_OFF),
            b"US0701100002250000!",
        ),
    ],
)
def test_bounds_are_inclusive_and_fields_keep_their_width(args, expected):
    assert build_profile_command(*args) == expected


@pytest.mark.parametrize(
    "profile_id,steps,end_mode",
    [
        (-1, [STEP], 0),
        (100, [STEP], 0),
        (1, [], 0),
        (1, [STEP] * 7, 0),
        (1, [STEP], 2),
        (1, [STEP], None),
        (1, [ProfileStep(149, minutes=1)], 0),
        (1, [ProfileStep(501, minutes=1)], 0),
        (1, [ProfileStep(225, minutes=-1)], 0),
        (1, [ProfileStep(225, minutes=1500)], 0),
        (1, [ProfileStep(225, food_temp=99)], 0),
        (1, [ProfileStep(225, food_temp=251)], 0),
        (1, [ProfileStep(225, minutes=5, food_temp=200)], 0),
        (1, [ProfileStep(225.5, minutes=5)], 0),
        (1, [STEP, ProfileStep(501, minutes=1)], 0),  # not only the first step
    ],
)
def test_out_of_bounds_profiles_raise(profile_id, steps, end_mode):
    with pytest.raises(ValueError):
        validate_profile(profile_id, steps, end_mode)
    with pytest.raises(ValueError):
        build_profile_command(profile_id, steps, end_mode)


@pytest.mark.parametrize("steps", [[ProfileStep(225)], [STEP, ProfileStep(225)]])
def test_a_step_needs_minutes_or_a_food_target(steps):
    with pytest.raises(ValueError, match="needs minutes or a food target"):
        validate_profile(1, steps, PROFILE_END_TURN_OFF)
    with pytest.raises(ValueError, match="needs minutes or a food target"):
        build_profile_command(1, steps, PROFILE_END_TURN_OFF)


def test_the_grill_ceiling_is_a_parameter():
    args = (1, [ProfileStep(550, minutes=5)], PROFILE_END_TURN_OFF)
    assert build_profile_command(*args, max_grill_temp=550) == b"US0101000055500000!"
    with pytest.raises(ValueError):
        build_profile_command(1, [ProfileStep(551, minutes=5)], 0, max_grill_temp=550)


def test_the_ceiling_cannot_exceed_the_field_width():
    with pytest.raises(ValueError):
        build_profile_command(1, [STEP], 0, max_grill_temp=1000)


# --- the Grill methods ----------------------------------------------------


def _sent(created) -> list[bytes]:
    return [data for sock in created for data, _ in sock.sent]


@pytest.mark.parametrize("reply", [b"OK", b"anything", None])
def test_start_profile_sends_the_command_and_returns_the_raw_reply(
    fake_socket, frame, reply
):
    created = fake_socket(lambda msg: frame() if msg == CODE_STATUS else reply)
    assert Grill("10.0.0.9").start_profile(*PULLED_PORK) == reply
    assert _sent(created) == [CODE_STATUS, PULLED_PORK_COMMAND]


@pytest.mark.parametrize("power", [0, 2, 3])
def test_start_profile_refuses_unless_the_grill_is_on(fake_socket, frame, power):
    created = fake_socket(lambda msg: frame(power_state=power))
    with pytest.raises(GmgError, match="must be on"):
        Grill("10.0.0.9").start_profile(*PULLED_PORK)
    assert _sent(created) == [CODE_STATUS]


def test_start_profile_does_not_trust_an_old_status(fake_socket, frame):
    """The grill was on at the last poll but has been turned off since."""
    power = {"state": 1}
    created = fake_socket(lambda msg: frame(power_state=power["state"]))
    grill = Grill("10.0.0.9")
    grill.status()
    power["state"] = 0
    with pytest.raises(GmgError):
        grill.start_profile(*PULLED_PORK)
    assert set(_sent(created)) == {CODE_STATUS}


def test_start_profile_refuses_when_the_status_cannot_be_read(fake_socket):
    created = fake_socket(lambda msg: None)
    with pytest.raises(GmgError):
        Grill("10.0.0.9").start_profile(*PULLED_PORK)
    assert set(_sent(created)) == {CODE_STATUS}


def test_start_profile_sends_nothing_for_an_invalid_profile(fake_socket, frame):
    created = fake_socket(lambda msg: frame())
    with pytest.raises(ValueError):
        Grill("10.0.0.9").start_profile(1, [ProfileStep(551, minutes=5)], 0)
    assert _sent(created) == []


def _typed_frame(frame, grill_type: int, power_state: int = 1) -> bytes:
    """A legacy-track, API 6 status frame reporting ``grill_type``."""
    raw = bytearray(frame(power_state=power_state))
    raw[8] = 6
    raw[35] = grill_type
    raw[41:52] = b"JB02SUF02.3"
    return bytes(raw)


HOT_PROFILE = (1, [STEP, ProfileStep(550, minutes=5)], PROFILE_END_TURN_OFF)


@pytest.mark.parametrize("grill_type", [1, 3])
def test_start_profile_allows_550_on_the_types_gmg_does(fake_socket, frame, grill_type):
    status = _typed_frame(frame, grill_type)
    created = fake_socket(lambda msg: status if msg == CODE_STATUS else b"OK")
    Grill("10.0.0.9").start_profile(*HOT_PROFILE)
    assert _sent(created) == [
        CODE_STATUS,
        build_profile_command(*HOT_PROFILE, max_grill_temp=550),
    ]


@pytest.mark.parametrize("power", [0, 1])
@pytest.mark.parametrize("grill_type", [0, 2, None])
def test_start_profile_refuses_550_on_any_other_type(
    fake_socket, frame, grill_type, power
):
    """Only the poll that reads the type goes out, never the profile."""
    status = (
        frame(power_state=power)
        if grill_type is None
        else _typed_frame(frame, grill_type, power)
    )
    created = fake_socket(lambda msg: status)
    with pytest.raises(ValueError, match="150-500"):
        Grill("10.0.0.9").start_profile(*HOT_PROFILE)
    assert _sent(created) == [CODE_STATUS]


def test_start_profile_uses_the_fresh_type_not_the_last_one(fake_socket, frame):
    reply = {"status": _typed_frame(frame, 3)}
    created = fake_socket(lambda msg: reply["status"])
    grill = Grill("10.0.0.9")
    grill.status()
    reply["status"] = _typed_frame(frame, 2)
    with pytest.raises(ValueError):
        grill.start_profile(*HOT_PROFILE)
    assert set(_sent(created)) == {CODE_STATUS}


@pytest.mark.parametrize("reply", [b"OK", None])
def test_stop_profile_sends_its_code(fake_socket, reply):
    created = fake_socket(lambda msg: reply)
    assert Grill("10.0.0.9").stop_profile() == reply
    assert _sent(created) == [b"UQ!"]
