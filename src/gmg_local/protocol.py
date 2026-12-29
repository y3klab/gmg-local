"""Pure protocol functions: no sockets, no clock, no I/O.

Everything here is a deterministic function of its input, so it can be tested
without a grill, without a network, and without Home Assistant.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Sequence

from .const import (
    CODE_PROFILE_START,
    GRILL_MODE_PROFILE,
    HIGH_TEMP_GRILL_TYPES,
    LEGACY_FIRMWARE_TRACKS,
    MAX_PROFILE_FOOD_TEMP_F,
    MAX_PROFILE_ID,
    MAX_PROFILE_STEP_MINUTES,
    MAX_PROFILE_STEPS,
    MAX_TEMP_F,
    MAX_TEMP_F_HIGH,
    MIN_PROFILE_FOOD_TEMP_F,
    MIN_TEMP_F,
    OFFSET_API_VERSION,
    OFFSET_FIRE_STATE,
    OFFSET_FIRE_STATE_PROGRESS,
    OFFSET_FIRMWARE_TRACK,
    OFFSET_GRILL_MODE,
    OFFSET_GRILL_SET_TEMP,
    OFFSET_GRILL_TEMP,
    OFFSET_GRILL_TYPE,
    OFFSET_POWER_STATE,
    OFFSET_PROBE_1_SET_TEMP,
    OFFSET_PROBE_1_TEMP,
    OFFSET_PROBE_2_SET_TEMP,
    OFFSET_PROBE_2_TEMP,
    OFFSET_PROFILE_ID,
    OFFSET_PROFILE_STEP,
    OFFSET_STEP_TIME_REMAINING,
    OFFSET_WARN_STATE,
    POLL_ACTIVE,
    POLL_IDLE,
    PROFILE_END_KEEP_WARM,
    PROFILE_END_TURN_OFF,
    PROFILE_FIELDS_MIN_API,
    PROFILE_FIELDS_MIN_LEN,
    STATUS_MIN_LEN,
    STEP_TIME_NONE,
)

_LOGGER = logging.getLogger(__name__)


class GmgError(Exception):
    """The grill could not be reached, answered unusably, or is not ready."""


def u16(low: int, high: int) -> int:
    """Combine a little-endian 16-bit pair.

    GMG temperatures are 16-bit little-endian (low byte + high byte * 256).
    Reading only the low byte wraps anything above 255 - a 350 F grill reports
    as 94 F - which is the single most consequential bug in the older public
    implementations.
    """
    return ((int(high) & 0xFF) << 8) | (int(low) & 0xFF)


def u32(b0: int, b1: int, b2: int, b3: int) -> int:
    """Combine a little-endian 32-bit quad. Used by ``warnState`` (24..27)."""
    return (
        ((int(b3) & 0xFF) << 24)
        | ((int(b2) & 0xFF) << 16)
        | ((int(b1) & 0xFF) << 8)
        | (int(b0) & 0xFF)
    )


def s32(b0: int, b1: int, b2: int, b3: int) -> int:
    """Combine a little-endian 32-bit quad as a signed (two's complement) value.

    Used by the step time remaining (20..23), where ``ff ff ff ff`` is ``-1``.
    """
    value = u32(b0, b1, b2, b3)
    return value - (1 << 32) if value & 0x80000000 else value


def status_min_len(frame: Sequence[int]) -> int:
    """The fewest bytes this status frame must have to be parsed.

    Firmware reporting API version 6 or higher (byte 8) must reach the length
    GMG's legacy app requires before reading bytes 35..39. Older firmware
    genuinely sends shorter frames and needs only the bytes always parsed.
    """
    if (
        len(frame) > OFFSET_API_VERSION
        and frame[OFFSET_API_VERSION] >= PROFILE_FIELDS_MIN_API
    ):
        return PROFILE_FIELDS_MIN_LEN
    return STATUS_MIN_LEN


def _has_legacy_profile_layout(frame: Sequence[int]) -> bool:
    """Whether bytes 35..39 can be read at GMG's legacy-app offsets.

    GMG's legacy app reads them from a frame of at least 41 bytes with API
    version 6 or higher. GMG's Prime app reads the profile id and step one byte
    earlier, and the one Prime-track frame captured (``DB020002_1.2``) fits its layout,
    so this also requires the frame's own firmware text to name a legacy track
    (``SU`` or ``WI`` at bytes 45..46). Anything else is left unparsed rather
    than read at offsets that may be wrong.
    """
    if len(frame) < OFFSET_FIRMWARE_TRACK + 2:
        return False
    if frame[OFFSET_API_VERSION] < PROFILE_FIELDS_MIN_API:
        return False
    track = bytes(frame[OFFSET_FIRMWARE_TRACK : OFFSET_FIRMWARE_TRACK + 2])
    return track in LEGACY_FIRMWARE_TRACKS


def parse_status(frame: Sequence[int]) -> dict[str, Any]:
    """Decode a status frame into a flat dict.

    :param frame: the raw bytes of a ``UR001!`` response, as a sequence of ints.
    :raises GmgError: if the frame is too short or otherwise unreadable.

    **A partial dict is never returned.** A short or garbled packet that decoded
    into ``{field: None, ...}`` would be indistinguishable from a grill genuinely
    reporting those values, so the whole parse fails instead and the caller keeps
    its last known-good reading.

    A frame is too short below 34 bytes, or below 41 when it reports API version
    6 or higher - see :func:`status_min_len`.

    Four fields can be ``None`` in a successful parse:

    - ``stepTimeRemaining`` is ``None`` when bytes 20-23 read ``-1``, meaning no
      countdown (no profile, or the step's timer has not started yet).
    - ``grillType``, ``profileId`` and ``profileStep`` (bytes 35-39) are ``None``
      unless the frame reports API version 6 or higher and names a legacy firmware track
      at bytes 45-46. Prime-track firmware lays these bytes out differently,
      and that layout is not yet confirmed.

    ``profileStep`` is zero-based. A finished profile is not in the frame: it
    shows as ``profileActive`` going from ``True`` to ``False``.
    """
    try:
        needed = status_min_len(frame)
        if len(frame) < needed:
            raise GmgError(f"{len(frame)} bytes is too short (need >= {needed})")
        state: dict[str, Any] = {
            # PowerState: 0 Off, 1 On, 2 Fan, 3 Cold Smoke.
            # 'on' is a legacy alias for 'powerState'; both are the same byte.
            "on": frame[OFFSET_POWER_STATE],
            "powerState": frame[OFFSET_POWER_STATE],
            "temp": u16(frame[OFFSET_GRILL_TEMP], frame[OFFSET_GRILL_TEMP + 1]),
            "grill_set_temp": u16(
                frame[OFFSET_GRILL_SET_TEMP], frame[OFFSET_GRILL_SET_TEMP + 1]
            ),
            "probe1_temp": u16(
                frame[OFFSET_PROBE_1_TEMP], frame[OFFSET_PROBE_1_TEMP + 1]
            ),
            "probe1_set_temp": u16(
                frame[OFFSET_PROBE_1_SET_TEMP], frame[OFFSET_PROBE_1_SET_TEMP + 1]
            ),
            "probe2_temp": u16(
                frame[OFFSET_PROBE_2_TEMP], frame[OFFSET_PROBE_2_TEMP + 1]
            ),
            "probe2_set_temp": u16(
                frame[OFFSET_PROBE_2_SET_TEMP], frame[OFFSET_PROBE_2_SET_TEMP + 1]
            ),
            "fireState": frame[OFFSET_FIRE_STATE],
            # Byte 33. GMG's own cloud API names this field `fireStateProgress`.
            # `fireStatePercentage` is retained as the emitted key for
            # compatibility with existing consumers.
            "fireStatePercentage": frame[OFFSET_FIRE_STATE_PROGRESS],
            "warnState": u32(
                frame[OFFSET_WARN_STATE],
                frame[OFFSET_WARN_STATE + 1],
                frame[OFFSET_WARN_STATE + 2],
                frame[OFFSET_WARN_STATE + 3],
            ),
            "apiVersion": frame[OFFSET_API_VERSION],
            # Byte 31, GMG's `grillMode`: 1 while a profile runs. Raw, plus the
            # boolean both GMG apps derive from it.
            "grillMode": frame[OFFSET_GRILL_MODE],
            "profileActive": frame[OFFSET_GRILL_MODE] == GRILL_MODE_PROFILE,
        }
        # Bytes 20-23: the current step's countdown in seconds; -1 is none.
        remaining = s32(
            frame[OFFSET_STEP_TIME_REMAINING],
            frame[OFFSET_STEP_TIME_REMAINING + 1],
            frame[OFFSET_STEP_TIME_REMAINING + 2],
            frame[OFFSET_STEP_TIME_REMAINING + 3],
        )
        state["stepTimeRemaining"] = None if remaining == STEP_TIME_NONE else remaining
        # Bytes 35-39: None unless the frame is known to use the legacy layout.
        legacy = _has_legacy_profile_layout(frame)
        state["grillType"] = frame[OFFSET_GRILL_TYPE] if legacy else None
        state["profileId"] = (
            u16(frame[OFFSET_PROFILE_ID], frame[OFFSET_PROFILE_ID + 1])
            if legacy
            else None
        )
        state["profileStep"] = (
            u16(frame[OFFSET_PROFILE_STEP], frame[OFFSET_PROFILE_STEP + 1])
            if legacy
            else None
        )
    except Exception as err:
        raise GmgError(f"could not parse status frame: {err}") from err

    _LOGGER.debug("Parsed status: %s", state)
    return state


def parse_firmware(raw: bytes) -> str:
    """Decode a ``UN!`` reply into the grill's firmware string, verbatim.

    :param raw: the raw bytes of a ``UN!`` response.
    :raises GmgError: if the reply is empty or not printable UTF-8.

    Observed on hardware (Jim Bowie, 2026-07-30): ``b"UNJB02SUF0_2.3"``. The
    leading ``UN`` matches the command bytes and may be an echo, but ``UL!``
    does not echo its command, so stripping it would be a guess - the string is
    returned exactly as the grill sent it. The status frame's bytes 9-15,
    labeled ``FirmwareDetails`` upstream, are binary and unrelated on the
    hardware observed; ``UN!`` is the firmware source.
    """
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as err:
        raise GmgError(f"firmware reply is not UTF-8: {raw!r}") from err
    if not text or not text.isprintable():
        raise GmgError(f"firmware reply is empty or unprintable: {raw!r}")
    return text


#: Model prefixes at bytes 2-3 of the ``UN!`` reply (after the ``UN``).
#: Conservative on purpose: JB is verified against hardware (an owner-confirmed
#: Jim Bowie reporting ``UNJB02SUF0_2.3``, 2026-07-30), and DB against a
#: contributor's Daniel Boone Prime reporting ``UNDB020002_1.2`` (README.md).
#: Anything else returns ``None`` rather than a guess.
_MODEL_PREFIXES = {
    "JB": "Jim Bowie",
    "DB": "Daniel Boone",
}


def model_for(firmware: str) -> str | None:
    """The grill model implied by a firmware string, or ``None`` if unknown.

    Pure and conservative: an unrecognized prefix is ``None``, never a guess.
    """
    if len(firmware) < 4:
        return None
    return _MODEL_PREFIXES.get(firmware[2:4])


def max_grill_temp_for(grill_type: int | None) -> int:
    """The highest grill temperature, in Fahrenheit, a grill type accepts.

    :param grill_type: ``grillType`` from a parsed status, or ``None`` if unknown.

    550 for the types GMG's legacy app allows it for (1 and 3), and 500 for any
    other type or an unknown one.
    """
    return MAX_TEMP_F_HIGH if grill_type in HIGH_TEMP_GRILL_TYPES else MAX_TEMP_F


@dataclass(frozen=True)
class ProfileStep:
    """One step of a cook profile: hold a grill temperature until something.

    Without ``food_temp`` this is a time step that lasts ``minutes``. With
    ``food_temp`` it is a food-probe step that lasts until the probe reaches
    that temperature, and ``minutes`` must be left out or 0. Giving neither is
    rejected by :func:`validate_profile`. Temperatures are Fahrenheit.

    An explicit ``minutes=0`` time step is within GMG's limits, but what a grill
    does with one is unverified.
    """

    grill_temp: int
    minutes: int | None = None
    food_temp: int | None = None


def _check_range(name: str, value: Any, low: int, high: int) -> None:
    """Raise ``ValueError`` unless ``value`` is a whole number in range.

    Non-integers are rejected rather than rounded: these go into fixed-width
    fields, where a float would be silently truncated.
    """
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError(f"{name} must be a whole number, got {value!r}")
    if not low <= value <= high:
        raise ValueError(f"{name} {value} outside {low}-{high}")


def validate_profile(
    profile_id: int,
    steps: Sequence[ProfileStep],
    end_mode: int,
    *,
    max_grill_temp: int = MAX_TEMP_F,
) -> None:
    """Check a cook profile against the limits GMG's legacy app enforces.

    :param max_grill_temp: the highest grill temperature a step may ask for;
        :func:`max_grill_temp_for` gives it for a grill type.
    :raises ValueError: naming the first value out of bounds.

    A food target of 0 is accepted because GMG's app accepts it. What a grill
    does with one is unknown.
    """
    # The wire field is three digits wide; a fourth would shift every later one.
    _check_range("max_grill_temp", max_grill_temp, MIN_TEMP_F, 999)
    _check_range("profile id", profile_id, 0, MAX_PROFILE_ID)
    if not 1 <= len(steps) <= MAX_PROFILE_STEPS:
        raise ValueError(
            f"a profile needs 1-{MAX_PROFILE_STEPS} steps, got {len(steps)}"
        )
    if end_mode not in (PROFILE_END_TURN_OFF, PROFILE_END_KEEP_WARM):
        raise ValueError(
            f"end mode must be {PROFILE_END_TURN_OFF} (Turn Off) or "
            f"{PROFILE_END_KEEP_WARM} (Keep Warm), got {end_mode!r}"
        )
    for number, step in enumerate(steps, start=1):
        where = f"step {number}"
        _check_range(
            f"{where} grill temperature", step.grill_temp, MIN_TEMP_F, max_grill_temp
        )
        if step.minutes is None and step.food_temp is None:
            raise ValueError(f"{where} needs minutes or a food target")
        if step.minutes is not None:
            _check_range(f"{where} minutes", step.minutes, 0, MAX_PROFILE_STEP_MINUTES)
        if step.food_temp is None:
            continue
        if step.minutes:
            raise ValueError(f"{where} has both minutes and a food target")
        if step.food_temp != 0:
            _check_range(
                f"{where} food target",
                step.food_temp,
                MIN_PROFILE_FOOD_TEMP_F,
                MAX_PROFILE_FOOD_TEMP_F,
            )


def build_profile_command(
    profile_id: int,
    steps: Sequence[ProfileStep],
    end_mode: int,
    *,
    max_grill_temp: int = MAX_TEMP_F,
) -> bytes:
    """Encode a cook profile as the ``US`` command that uploads and starts it.

    The format is the one GMG's Android apps build: ``US``, a two-digit profile
    id, a two-digit step count, then for each step its mode (0 time, 1 food
    probe), four-digit minutes, three-digit grill temperature and three-digit
    food target, then the end mode and ``!``. The unused field of a step is
    zeros.

    :raises ValueError: if :func:`validate_profile` rejects the profile.

    .. warning::
       UNVERIFIED against hardware - no grill has been sent this command yet.
    """
    validate_profile(profile_id, steps, end_mode, max_grill_temp=max_grill_temp)
    body = "".join(
        f"{0 if step.food_temp is None else 1:01d}{step.minutes or 0:04d}"
        f"{step.grill_temp:03d}{step.food_temp or 0:03d}"
        for step in steps
    )
    text = f"{profile_id:02d}{len(steps):02d}{body}{end_mode:01d}!"
    return CODE_PROFILE_START + text.encode("ascii")


def poll_interval_for(state: dict[str, Any] | None) -> int:
    """Seconds to wait before the next poll, given a parsed status dict.

    Active means the grill is doing something (On / Fan / Cold Smoke); Off is
    idle. A missing or unparsable ``powerState`` counts as active: if we do not
    know what the grill is doing, look again sooner rather than later.
    """
    if not state:
        return POLL_ACTIVE
    power = state.get("powerState")
    if power is None:
        return POLL_ACTIVE
    return POLL_IDLE if power == 0 else POLL_ACTIVE
