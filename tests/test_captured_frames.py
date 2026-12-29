"""Tests built from genuine captured status frames, not reconstructed ones.

Every frame here is a real ``UR001!`` reply, copied byte for byte:

- **Jim Bowie test cook, 2026-12-28** (firmware ``UNJB02SUF0_2.3``, API 6).
  The maintainer's own grill ran a three-step profile started from GMG's
  legacy app: 5 minutes each at 180, 200 and 180 F, ending with Turn Off. The
  only traffic sent from here was a read-only ``UR001!`` about every 90 seconds.
- **Published captures** recorded in README.md: the Jim Bowie at rest
  (2026-10-25) and the Daniel Boone Prime (``UNDB020002_1.2``, API 5).

Unlike the reconstructed fixtures in ``test_protocol.py``, these do test the
offsets: the step index, profile id and countdown move here exactly as the
grill was seen to move through the cook.
"""

from __future__ import annotations

import pytest

from gmg_local import GmgError, Grill, max_grill_temp_for, parse_status
from gmg_local.const import CODE_STATUS
from gmg_local.protocol import s32


def _frame(hexstr: str) -> bytes:
    frame = bytes.fromhex(hexstr)
    assert len(frame) == 52 and frame[:2] == b"UR"
    return frame


# --- Jim Bowie test cook, 2026-12-28 --------------------------------------

#: 12:07:45, before the cook: grill off, no profile.
JB_IDLE = _frame(
    "55 52 36 00 5f 02 96 00 06 0c 14 32 16 19 15 19 61 02 00 00 ff ff ff ff "
    "00 00 00 00 00 00 00 00 01 00 00 03 00 00 00 00 00 4a 42 30 32 53 55 46 "
    "30 32 2e 33"
)
#: 12:46:01, profile just started: step 0 (180 F), timer not started yet.
JB_STEP_0_WAITING = _frame(
    "55 52 94 00 5f 02 b4 00 06 0c 14 32 16 19 15 19 61 02 00 00 ff ff ff ff "
    "00 00 00 00 00 00 01 01 02 4b 00 03 06 00 00 00 00 4a 42 30 32 53 55 46 "
    "30 32 2e 33"
)
#: 13:08:56, step 0 counting down: 286 s left.
JB_STEP_0_COUNTING = _frame(
    "55 52 ac 00 5f 02 b4 00 06 0c 14 32 16 19 15 19 61 02 00 00 1e 01 00 00 "
    "00 00 00 00 00 00 01 01 03 64 00 03 06 00 00 00 00 4a 42 30 32 53 55 46 "
    "30 32 2e 33"
)
#: 13:16:50, step 1 (200 F), timer not started yet.
JB_STEP_1_WAITING = _frame(
    "55 52 b5 00 5f 02 c8 00 06 0c 14 32 16 19 15 19 61 02 00 00 ff ff ff ff "
    "00 00 00 00 00 00 01 01 03 64 00 03 06 00 01 00 00 4a 42 30 32 53 55 46 "
    "30 32 2e 33"
)
#: 13:29:06, step 1 counting down: 287 s left.
JB_STEP_1_COUNTING = _frame(
    "55 52 c3 00 5f 02 c8 00 06 0c 14 32 16 19 15 19 61 02 00 00 1f 01 00 00 "
    "00 00 00 00 00 00 01 01 03 64 00 03 06 00 01 00 00 4a 42 30 32 53 55 46 "
    "30 32 2e 33"
)
#: 13:35:17, step 2 (180 F), timer not started yet.
JB_STEP_2_WAITING = _frame(
    "55 52 bf 00 5f 02 b4 00 06 0c 14 32 16 19 15 19 61 02 00 00 ff ff ff ff "
    "00 00 00 00 00 00 01 01 03 64 00 03 06 00 02 00 00 4a 42 30 32 53 55 46 "
    "30 32 2e 33"
)
#: 13:38:17, step 2 counting down: 247 s left.
JB_STEP_2_COUNTING = _frame(
    "55 52 b1 00 5f 02 b4 00 06 0c 14 32 16 19 15 19 61 02 00 00 f7 00 00 00 "
    "00 00 00 00 00 00 01 01 03 64 00 03 06 00 02 00 00 4a 42 30 32 53 55 46 "
    "30 32 2e 33"
)
#: 13:42:48, profile finished: flag back to 0, grill in fan mode (Turn Off).
JB_FINISHED = _frame(
    "55 52 9b 00 5f 02 b4 00 06 0c 14 32 16 19 15 19 61 02 00 00 ff ff ff ff "
    "00 00 00 00 00 00 02 00 04 4b 00 03 00 00 00 00 00 4a 42 30 32 53 55 46 "
    "30 32 2e 33"
)

# --- published captures (README.md) ---------------------------------------

#: Jim Bowie at rest, 2026-10-25.
JB_AT_REST_2026_10_25 = _frame(
    "55 52 55 00 5f 02 96 00 06 0c 14 32 16 19 15 19 61 02 00 00 ff ff ff ff "
    "00 00 00 00 00 00 00 00 01 00 00 03 00 00 00 00 00 4a 42 30 32 53 55 46 "
    "30 32 2e 33"
)
#: Daniel Boone Prime, 2026-10-18, captured by m3rrym4n (y3klab/gmg-ha#2).
DB_PRIME_2026_10_18 = _frame(
    "55 52 43 00 59 02 96 00 05 0b 14 32 19 19 19 19 59 02 00 00 ff ff ff ff "
    "00 00 00 00 00 00 00 00 01 00 00 00 00 00 00 00 03 44 42 30 32 30 30 30 "
    "32 31 2e 32"
)
#: Daniel Boone Prime, low pellet sensor tripped (same contributor).
DB_PRIME_LOW_PELLET = _frame(
    "55 52 45 00 59 02 96 00 05 0b 14 32 19 19 19 19 59 02 00 00 ff ff ff ff "
    "80 00 00 00 00 00 00 00 01 00 00 00 00 00 00 00 03 44 42 30 32 30 30 30 "
    "32 31 2e 32"
)


# The cook in order: (name, frame, setpoint, profileActive, profileId,
# profileStep, stepTimeRemaining).
COOK = [
    ("idle", JB_IDLE, 150, False, 0, 0, None),
    ("step 0 waiting", JB_STEP_0_WAITING, 180, True, 6, 0, None),
    ("step 0 counting", JB_STEP_0_COUNTING, 180, True, 6, 0, 286),
    ("step 1 waiting", JB_STEP_1_WAITING, 200, True, 6, 1, None),
    ("step 1 counting", JB_STEP_1_COUNTING, 200, True, 6, 1, 287),
    ("step 2 waiting", JB_STEP_2_WAITING, 180, True, 6, 2, None),
    ("step 2 counting", JB_STEP_2_COUNTING, 180, True, 6, 2, 247),
    ("finished", JB_FINISHED, 180, False, 0, 0, None),
]


@pytest.mark.parametrize(
    "name,frame,setpoint,active,profile_id,step,remaining",
    COOK,
    ids=[row[0] for row in COOK],
)
def test_test_cook_frames_decode(
    name, frame, setpoint, active, profile_id, step, remaining
):
    state = parse_status(frame)
    assert state["grill_set_temp"] == setpoint
    assert state["grillMode"] == (1 if active else 0)
    assert state["profileActive"] is active
    assert state["profileId"] == profile_id
    assert state["profileStep"] == step
    assert state["stepTimeRemaining"] == remaining
    assert state["apiVersion"] == 6
    assert state["grillType"] == 3


def test_step_setpoints_follow_the_profile():
    """The grill steps its own setpoint: 180, 200, 180, as programmed."""
    by_step = {}
    for _, frame, *_ in COOK:
        state = parse_status(frame)
        if state["profileActive"]:
            by_step.setdefault(state["profileStep"], state["grill_set_temp"])
    assert by_step == {0: 180, 1: 200, 2: 180}


def test_finished_is_the_flag_dropping_not_a_field():
    """No byte says "finished". The flag drops 1 -> 0 and id and step reset.

    The profile ended with Turn Off, so power state moves 1 (On) -> 2 (Fan).
    """
    last_running = parse_status(JB_STEP_2_COUNTING)
    finished = parse_status(JB_FINISHED)
    assert last_running["profileActive"] and not finished["profileActive"]
    assert (finished["profileId"], finished["profileStep"]) == (0, 0)
    assert (last_running["powerState"], finished["powerState"]) == (1, 2)
    assert "profileFinished" not in finished


def test_countdown_is_signed_little_endian_seconds():
    assert s32(0xFF, 0xFF, 0xFF, 0xFF) == -1
    assert s32(0x1E, 0x01, 0x00, 0x00) == 286
    assert s32(0x00, 0x00, 0x00, 0x80) == -(1 << 31)
    assert s32(0xFF, 0xFF, 0xFF, 0x7F) == (1 << 31) - 1


# --- published captures ----------------------------------------------------


def test_jim_bowie_at_rest_reads_no_profile():
    state = parse_status(JB_AT_REST_2026_10_25)
    assert state["profileActive"] is False
    assert state["stepTimeRemaining"] is None
    assert (state["profileId"], state["profileStep"]) == (0, 0)


@pytest.mark.parametrize("frame", [DB_PRIME_2026_10_18, DB_PRIME_LOW_PELLET])
def test_prime_track_frames_leave_35_to_39_unparsed(frame):
    """GMG's Prime app reads these bytes one position earlier.

    The legacy offsets are unconfirmed on Prime-track firmware, so the fields
    are ``None`` rather than a guess. Byte 31 and the countdown are common to
    both apps and still parse.
    """
    state = parse_status(frame)
    assert state["apiVersion"] == 5
    assert state["grillType"] is None
    assert state["profileId"] is None
    assert state["profileStep"] is None
    assert state["profileActive"] is False
    assert state["stepTimeRemaining"] is None


def test_legacy_layout_needs_api_6():
    """A legacy-track frame reporting API 5 is not read at the legacy offsets."""
    frame = bytearray(JB_STEP_1_COUNTING)
    frame[8] = 5
    state = parse_status(frame)
    assert state["grillType"] is None
    assert state["profileStep"] is None
    assert state["profileActive"] is True  # byte 31 does not depend on it


def test_legacy_layout_needs_a_legacy_firmware_track():
    """Digits at bytes 45-46, as on Prime-track firmware, leave 35-39 unparsed."""
    frame = bytearray(JB_STEP_1_COUNTING)
    frame[45:47] = b"00"
    assert parse_status(frame)["profileId"] is None
    assert parse_status(frame)["grillType"] is None
    frame[45:47] = b"WI"  # GMG's legacy app's alternate track
    assert parse_status(frame)["profileId"] == 6
    assert parse_status(frame)["grillType"] == 3


@pytest.mark.parametrize("api_version", [6, 7])
@pytest.mark.parametrize("length", [34, 40])
def test_truncated_api_6_frames_fail_the_whole_parse(length, api_version):
    """Below 41 bytes an API 6+ frame is a short packet, not a partial status."""
    frame = bytearray(JB_STEP_1_COUNTING[:length])
    frame[8] = api_version
    with pytest.raises(GmgError):
        parse_status(frame)


@pytest.mark.parametrize("length", [34, 40])
def test_older_firmware_keeps_the_34_byte_floor(length):
    state = parse_status(DB_PRIME_LOW_PELLET[:length])
    assert state["apiVersion"] == 5
    assert state["warnState"] == 0x80
    assert state["profileId"] is None
    assert state["profileStep"] is None


@pytest.mark.parametrize("length", [41, 46])
def test_api_6_frames_without_the_track_leave_35_to_39_unparsed(length):
    """Long enough to accept, but nothing says which layout the frame uses."""
    state = parse_status(JB_STEP_1_COUNTING[:length])
    assert state["profileActive"] is True
    assert state["stepTimeRemaining"] == 287
    assert state["grillType"] is None
    assert state["profileId"] is None
    assert state["profileStep"] is None


@pytest.mark.parametrize("length", [34, 40])
def test_status_retries_a_truncated_api_6_reply(fake_socket, length):
    replies = iter([JB_STEP_1_COUNTING[:length], JB_STEP_1_COUNTING])
    fake_socket(lambda msg: next(replies))
    grill = Grill("10.0.0.9")
    assert grill.status(retries=2)["profileStep"] == 1
    assert grill.last_frame == JB_STEP_1_COUNTING


def test_truncated_api_6_replies_are_reported_as_short(fake_socket):
    fake_socket(lambda msg: JB_STEP_1_COUNTING[:40])
    grill = Grill("10.0.0.9")
    with pytest.raises(GmgError, match=r"2 too short: \[40, 40\]"):
        grill.status(retries=2)
    assert grill.last_frame is None
    assert grill.state == {}


def test_api_6_reply_missing_its_head_is_reported_as_a_bad_header(fake_socket):
    fake_socket(lambda msg: JB_STEP_1_COUNTING[13:])
    with pytest.raises(GmgError, match=r"0 too short: \[\], 1 bad header: \[39\]"):
        Grill("10.0.0.9").status(retries=1)


# --- the grill temperature ceiling follows the grill type -----------------


@pytest.mark.parametrize(
    "grill_type,ceiling",
    [(1, 550), (3, 550), (0, 500), (2, 500), (4, 500), (255, 500), (None, 500)],
)
def test_ceiling_for_each_grill_type(grill_type, ceiling):
    assert max_grill_temp_for(grill_type) == ceiling


def test_jim_bowie_accepts_550_after_a_status(fake_socket):
    """The ceiling comes from the last status; set_temp adds no poll of its own."""
    created = fake_socket(lambda msg: JB_IDLE if msg == CODE_STATUS else b"OK")
    grill = Grill("10.0.0.9")

    assert grill.max_grill_temp == 500
    with pytest.raises(ValueError, match="150-500"):
        grill.set_temp(550)
    assert created == []

    grill.status()
    assert grill.max_grill_temp == 550
    grill.set_temp(550)
    with pytest.raises(ValueError, match="150-550"):
        grill.set_temp(551)
    assert [data for sock in created for data, _ in sock.sent] == [
        CODE_STATUS,
        b"UT550!",
    ]


def test_prime_track_grill_stays_at_500(fake_socket):
    created = fake_socket(lambda msg: DB_PRIME_LOW_PELLET)
    grill = Grill("10.0.0.9")
    grill.status()
    assert grill.max_grill_temp == 500
    with pytest.raises(ValueError):
        grill.set_temp(501)
    assert len(created) == 1


def test_a_failed_poll_keeps_the_last_known_ceiling(fake_socket):
    reply = {"status": JB_IDLE}
    fake_socket(lambda msg: reply["status"])
    grill = Grill("10.0.0.9")
    grill.status()
    reply["status"] = None
    with pytest.raises(GmgError):
        grill.status()
    assert grill.max_grill_temp == 550
