"""Protocol constants for Green Mountain Grills Wi-Fi controllers.

Offsets are into the status frame returned by the ``UR001!`` poll. They are
facts about the wire format, established by observation and corroborated across
several independent implementations - see README.md for provenance.
"""

from __future__ import annotations

#: UDP port the grill listens on.
UDP_PORT = 8080

# --- commands -------------------------------------------------------------

CODE_SERIAL = b"UL!"
CODE_STATUS = b"UR001!"

#: Firmware query. Observed reply from hardware (Jim Bowie, 2026-07-30):
#: ``b"UNJB02SUF0_2.3"``. The leading ``UN`` matches the command bytes and may
#: be an echo - but ``UL!`` does not echo, so stripping it would be a guess and
#: the reply is surfaced verbatim. Command name corroborated by
#: brandenc40/green-mountain-grill (``GetFirmware``).
CODE_FIRMWARE = b"UN!"
CODE_POWER_ON = b"UK001!"
CODE_POWER_ON_COLD_SMOKE = b"UK002!"
CODE_POWER_OFF = b"UK004!"

#: Cook profile writes, read from GMG's own Android apps (legacy 2.5.5, 2.6.4
#: and 2.7.3; Prime 1.3.22 and 1.4.0).
#:
#: .. warning::
#:    UNVERIFIED against hardware - neither command has been sent to a grill.
CODE_PROFILE_START = b"US"  # prefix; see protocol.build_profile_command
CODE_PROFILE_STOP = b"UQ!"

# --- temperature bounds ---------------------------------------------------

MIN_TEMP_F = 150
#: Ceiling for every grill not known to go higher. For one grill's own ceiling
#: use :func:`~gmg_local.protocol.max_grill_temp_for` or ``Grill.max_grill_temp``.
MAX_TEMP_F = 500
#: Ceiling for the grill types in :data:`HIGH_TEMP_GRILL_TYPES`.
MAX_TEMP_F_HIGH = 550
#: Grill types (status byte 35) GMG's legacy app allows a 550 F setpoint for.
#: Confirmed on hardware for type 3 only: a Jim Bowie (``JB02SUF02.3``) accepted
#: ``UT550!`` and read back a 550 F setpoint.
HIGH_TEMP_GRILL_TYPES = frozenset({1, 3})

MIN_TEMP_F_PROBE = 32
MAX_TEMP_F_PROBE = 257

#: Sent as a probe target to mean "no target" rather than a real temperature.
#: Deliberately below :data:`MIN_TEMP_F_PROBE`, so range checks must allow it
#: explicitly.
#:
#: .. warning::
#:    UNVERIFIED against hardware - whether the grill treats 0 as "clear" or
#:    simply ignores it has not been tested.
PROBE_TARGET_CLEAR = 0

# --- cook profile bounds, as GMG's legacy app validates them ---------------

MAX_PROFILE_ID = 99
MAX_PROFILE_STEPS = 6
MAX_PROFILE_STEP_MINUTES = 1499
MIN_PROFILE_FOOD_TEMP_F = 100
MAX_PROFILE_FOOD_TEMP_F = 250

#: What the grill does when a profile's last step completes.
PROFILE_END_TURN_OFF = 0
PROFILE_END_KEEP_WARM = 1

# --- status frame layout --------------------------------------------------

OFFSET_GRILL_TEMP = 2  # + 3 high byte
OFFSET_PROBE_1_TEMP = 4  # + 5 high byte
OFFSET_GRILL_SET_TEMP = 6  # + 7 high byte
OFFSET_API_VERSION = 8
OFFSET_PROBE_2_TEMP = 16  # + 17 high byte
OFFSET_PROBE_2_SET_TEMP = 18  # + 19 high byte
#: The current profile step's remaining time: signed 32-bit little-endian
#: seconds, 20..23. GMG's legacy app shows it as the countdown on the current
#: step only; its cloud API calls it ``profileRemainingTime``. ``-1``
#: (``ff ff ff ff``) means no countdown: no profile, or a step whose timer has
#: not started because the grill is not yet near the step's setpoint.
OFFSET_STEP_TIME_REMAINING = 20  # 4-byte signed little-endian, 20..23
#: Value of :data:`OFFSET_STEP_TIME_REMAINING` meaning "no countdown".
STEP_TIME_NONE = -1
#: GMG's own field: ``mWarnCode`` in its Android app, ``warningCode`` in its
#: cloud API (which encodes low pellet as 2, not 128). Observed on hardware:
#: byte 24 reads ``0x80`` while the low pellet sensor is tripped and returns to
#: ``0x00`` on refill. No other bit has been observed - see README.md.
OFFSET_WARN_STATE = 24  # 4-byte little-endian, 24..27
OFFSET_PROBE_1_SET_TEMP = 28  # + 29 high byte
OFFSET_POWER_STATE = 30
#: Profile flag. GMG's name is ``grillMode``; both GMG apps treat 1 as "profile
#: running". Observed on hardware (Jim Bowie, 2026-12-28): 1 for the whole of a
#: profile, 0 before it and after it finished.
OFFSET_GRILL_MODE = 31
GRILL_MODE_PROFILE = 1
OFFSET_FIRE_STATE = 32
OFFSET_FIRE_STATE_PROGRESS = 33

# Bytes 35..39 on legacy-track firmware. GMG's legacy Android app reads them
# only from a frame of at least 41 bytes with API version 6 or higher. GMG's
# Prime app reads profile id, step and a paused flag one byte earlier (35, 37,
# 39), and the one Prime-track frame captured fits that layout, so these offsets
# are applied only when the frame names a legacy firmware track - see
# :data:`LEGACY_FIRMWARE_TRACKS`.

#: GMG's grill type code. The Jim Bowie reports 3. It decides the highest
#: setpoint allowed - see :data:`HIGH_TEMP_GRILL_TYPES`.
OFFSET_GRILL_TYPE = 35
OFFSET_PROFILE_ID = 36  # + 37 high byte
OFFSET_PROFILE_STEP = 38  # + 39 high byte, zero-based
#: Shortest usable frame at API version 6 or higher: GMG's legacy app requires
#: this length before reading bytes 35..39.
PROFILE_FIELDS_MIN_LEN = 41
#: Lowest API version (byte 8) whose bytes 35..39 are read, per GMG's legacy app.
PROFILE_FIELDS_MIN_API = 6

#: Bytes 41..51 hold the firmware string without its ``UN`` and underscore, so
#: ``UNJB02SUF0_2.3`` arrives as ``JB02SUF02.3``. Bytes 45..46 are its track
#: code: GMG's legacy app reads ``SU`` as its "latest" track and ``WI`` as the
#: alternate. Prime-track firmware puts digits there (``DB020002`` -> ``00``).
OFFSET_FIRMWARE_TRACK = 45  # + 46
LEGACY_FIRMWARE_TRACKS = (b"SU", b"WI")

#: Shortest frame the parser can read, given the highest offset it always
#: touches (33). Frames reporting API version 6 or higher must be at least
#: :data:`PROFILE_FIELDS_MIN_LEN` bytes instead.
#:
#: A healthy grill answers ``UR001!`` with **52** bytes. Anything shorter is a
#: truncated or stray datagram, not data: retry it like a timeout rather than
#: parsing it. Making the parser strict without this guard once turned a rare
#: short packet into "every entity unavailable".
STATUS_MIN_LEN = 34

#: Frame length actually observed from a healthy grill. Bytes 35..39 are parsed
#: on legacy-track firmware only, and bytes 45..46 are read only to tell the
#: track; the rest of 34..51 is received and not parsed. On every captured frame
#: (Daniel Boone Prime and Jim Bowie) bytes 41..51 are the firmware string in
#: ASCII. ``gmg`` 0.0.4 on PyPI labels 48 and 50 as pellet alarms, but those are
#: hex-string positions, not byte offsets: 48 is byte 24,
#: :data:`OFFSET_WARN_STATE`. Neither GMG app reads byte 34 - see README.md.
STATUS_OBSERVED_LEN = 52

#: First two bytes of every genuine ``UR001!`` reply (``55 52``, ASCII ``UR``).
#:
#: A datagram that arrives missing its first few bytes can still be 34+ bytes
#: long, so the length guard alone lets it through and the parser reads it at
#: the wrong offsets. A grill at rest reported temp 2821 and set temp 6425 this
#: way (6 bytes missing) and temp 22809 / set temp 65280 (13 bytes missing).
STATUS_HEADER = b"UR"

# --- enumerations ---------------------------------------------------------

#: Byte 30 while the grill is lit.
POWER_STATE_ON = 1

#: Byte 30. Values confirmed against hardware.
POWER_STATE = {
    0: "Off",
    POWER_STATE_ON: "On",
    2: "Fan",
    3: "Cold Smoke",
}

#: Byte 32. Matches the enumeration in brandenc40/green-mountain-grill, which
#: is validated there (unlike byte 33).
FIRE_STATE = {
    0: "Default",
    1: "Off",
    2: "Startup",
    3: "Running",
    4: "Cool Down",
    5: "Fail",
    198: "Cold Smoke",
}

# --- polling --------------------------------------------------------------

#: Seconds between polls while the grill is doing something.
POLL_ACTIVE = 10

#: Seconds between polls while the grill is off. A cooking grill is worth
#: watching closely; an idle one is not worth a round-trip every 10s for hours.
POLL_IDLE = 60
