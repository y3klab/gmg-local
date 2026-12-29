"""The grill itself: one device, one UDP conversation at a time."""

from __future__ import annotations

import ipaddress
import logging
import socket
import threading
from typing import Any, Sequence

from .const import (
    CODE_FIRMWARE,
    CODE_POWER_OFF,
    CODE_POWER_ON,
    CODE_POWER_ON_COLD_SMOKE,
    CODE_PROFILE_STOP,
    CODE_SERIAL,
    CODE_STATUS,
    MAX_TEMP_F,
    MAX_TEMP_F_HIGH,
    MAX_TEMP_F_PROBE,
    MIN_TEMP_F,
    MIN_TEMP_F_PROBE,
    POWER_STATE,
    POWER_STATE_ON,
    PROBE_TARGET_CLEAR,
    STATUS_HEADER,
    STATUS_MIN_LEN,
    UDP_PORT,
)
from .protocol import (
    GmgError,
    ProfileStep,
    build_profile_command,
    max_grill_temp_for,
    parse_firmware,
    parse_status,
    status_min_len,
    validate_profile,
)

_LOGGER = logging.getLogger(__name__)


class Grill:
    """A single Green Mountain Grills Wi-Fi controller on the local network."""

    UDP_PORT = UDP_PORT
    MIN_TEMP_F = MIN_TEMP_F
    MAX_TEMP_F = MAX_TEMP_F
    MIN_TEMP_F_PROBE = MIN_TEMP_F_PROBE
    MAX_TEMP_F_PROBE = MAX_TEMP_F_PROBE
    PROBE_TARGET_CLEAR = PROBE_TARGET_CLEAR
    CODE_SERIAL = CODE_SERIAL
    CODE_STATUS = CODE_STATUS
    CODE_FIRMWARE = CODE_FIRMWARE

    def __init__(self, ip: str, serial_number: str = "") -> None:
        if not ipaddress.ip_address(ip):
            raise ValueError(f"not a usable IPv4/IPv6 address: {ip!r}")

        _LOGGER.debug("Initializing grill %s with serial number %s", ip, serial_number)

        self._ip = ip
        self._serial_number = serial_number
        self._firmware = ""
        self.state: dict[str, Any] = {}
        #: The raw bytes of the last status reply accepted by :meth:`status`,
        #: kept so a consumer can show it for diagnosis. ``None`` until then.
        self.last_frame: bytes | None = None

        # The grill serves ONE client at a time, so serialize our own traffic:
        # a status poll landing on top of a set_temp loses one of the two.
        self._io_lock = threading.Lock()

    @property
    def ip(self) -> str:
        """The grill's address on the network."""
        return self._ip

    @property
    def serial_number(self) -> str:
        """The serial number reported at discovery, e.g. ``GMG...``."""
        return self._serial_number

    @property
    def max_grill_temp(self) -> int:
        """The highest target :meth:`set_temp` accepts now, in Fahrenheit.

        Follows the grill type in the last accepted :meth:`status`; reading it
        sends nothing. 500 until a status has reported a type that allows 550.
        """
        return max_grill_temp_for(self.state.get("grillType"))

    # --- reads ------------------------------------------------------------

    def status(self, retries: int = 5) -> dict[str, Any]:
        """Poll once and return the decoded status.

        Retries on silence **and on junk**. The grill occasionally answers with a
        truncated datagram; that is a transport artifact, and parsing it would
        either raise or invent missing fields. It is treated exactly like a
        timeout. "Junk" is a reply that is too short, or that does not start with
        the ``UR`` header: a datagram missing its first few bytes can still be
        long enough to pass the length check and would be read at the wrong
        offsets. Every rejected reply is logged at debug level as raw hex.

        No caching and no stale-value grace period - the caller owns both.
        A raise means "this poll failed", not "the device is gone".
        """
        raw = None
        silent = 0
        short: list[int] = []
        bad_header: list[int] = []

        for _ in range(retries):
            candidate = self.send(CODE_STATUS)
            if candidate is None:
                silent += 1
                continue
            has_header = candidate.startswith(STATUS_HEADER)
            needed = status_min_len(candidate) if has_header else STATUS_MIN_LEN
            if len(candidate) < needed:
                short.append(len(candidate))
                _LOGGER.debug(
                    "Short status packet from %s: %d bytes (need >= %d) - retrying: %s",
                    self._ip,
                    len(candidate),
                    needed,
                    candidate.hex(" "),
                )
                continue
            if not has_header:
                bad_header.append(len(candidate))
                _LOGGER.debug(
                    "Status packet from %s has the wrong header: %d bytes, "
                    "expected it to start with %s - retrying: %s",
                    self._ip,
                    len(candidate),
                    STATUS_HEADER.hex(" "),
                    candidate.hex(" "),
                )
                continue
            raw = candidate
            break

        if raw is None:
            raise GmgError(
                f"no usable status from grill at {self._ip} after {retries} tries "
                f"({silent} silent, {len(short)} too short: {short}, "
                f"{len(bad_header)} bad header: {bad_header})"
            )

        self.last_frame = bytes(raw)
        self.state = parse_status(list(raw))
        return self.state

    def serial(self) -> str:
        """Ask the grill for its serial number, and cache it."""
        self._serial_number = self.send(CODE_SERIAL).decode("utf-8")
        return self._serial_number

    def firmware(self, retries: int = 5) -> str:
        """Ask the grill for its firmware string, and cache it.

        The reply is surfaced verbatim - see
        :func:`~gmg_local.protocol.parse_firmware` for what "verbatim" means
        here and why the leading ``UN`` is not stripped.

        Retries on silence and on junk, like :meth:`status`: the grill drops
        the occasional datagram even when healthy (observed ~1 in 3 on an idle
        grill), and that is a transport artifact rather than an answer.
        """
        silent = 0
        bad: list[bytes] = []

        for _ in range(retries):
            raw = self.send(CODE_FIRMWARE)
            if raw is None:
                silent += 1
                continue
            try:
                self._firmware = parse_firmware(raw)
            except GmgError:
                bad.append(raw)
                continue
            return self._firmware

        raise GmgError(
            f"no usable firmware reply from grill at {self._ip} after "
            f"{retries} tries ({silent} silent, {len(bad)} unparsable: {bad})"
        )

    @property
    def firmware_version(self) -> str:
        """The firmware string from the last :meth:`firmware` call, or ``""``."""
        return self._firmware

    # --- writes -----------------------------------------------------------

    def set_temp(self, target_temp: int) -> bytes | None:
        """Set the grill's target temperature, in Fahrenheit.

        :raises ValueError: if the target is below 150 or above
            :attr:`max_grill_temp`; nothing is sent. That ceiling is 500 until
            :meth:`status` has been read, because this method does not poll.
        """
        ceiling = self.max_grill_temp
        if target_temp < MIN_TEMP_F or target_temp > ceiling:
            raise ValueError(
                f"grill target {target_temp}F outside {MIN_TEMP_F}-{ceiling}F"
            )
        return self.send(b"UT" + str(target_temp).encode() + b"!")

    def set_temp_probe(self, target_temp: int, probe_number: int) -> bytes | None:
        """Set a food probe's target temperature, in Fahrenheit.

        :data:`~gmg_local.const.PROBE_TARGET_CLEAR` (0) is allowed through as "no
        target"; every other value must be a physically valid probe temperature.

        .. warning::
           The grill **silently discards probe writes while it is off** - a write
           of 203 reads back as 0, with no error. Callers should not display a
           target the grill never accepted.
        """
        if target_temp != PROBE_TARGET_CLEAR and (
            target_temp < MIN_TEMP_F_PROBE or target_temp > MAX_TEMP_F_PROBE
        ):
            raise ValueError(
                f"probe target {target_temp}F outside "
                f"{MIN_TEMP_F_PROBE}-{MAX_TEMP_F_PROBE}F (or {PROBE_TARGET_CLEAR} to clear)"
            )

        if probe_number == 1:
            message = b"UF" + str(target_temp).encode() + b"!"
        elif probe_number == 2:
            message = b"Uf" + str(target_temp).encode() + b"!"
        else:
            raise ValueError(f"Probe number must be 1 or 2, got {probe_number}")

        return self.send(message)

    def power_on(self) -> bytes | None:
        """Power on the grill."""
        return self.send(CODE_POWER_ON)

    def power_on_cool(self) -> bytes | None:
        """Power on the grill in cold smoke mode."""
        return self.send(CODE_POWER_ON_COLD_SMOKE)

    def power_off(self) -> bytes | None:
        """Power off the grill. It runs its own cool-down afterwards."""
        return self.send(CODE_POWER_OFF)

    def start_profile(
        self, profile_id: int, steps: Sequence[ProfileStep], end_mode: int
    ) -> bytes | None:
        """Upload a cook profile and start it. The grill must already be lit.

        Polls :meth:`status` first and sends nothing unless power state is On,
        as GMG's app refuses with "You must start the grill first". A fresh poll
        is used because :attr:`state` may be hours old. The same poll gives the
        grill type, which decides whether a step may go above 500 F.

        :param end_mode: ``PROFILE_END_TURN_OFF`` or ``PROFILE_END_KEEP_WARM``.
        :returns: the raw reply, or ``None`` if none came. Neither says whether
            the profile started: check ``profileActive`` in a later status.
        :raises ValueError: if the profile is out of bounds; it is not sent. A
            profile no grill type allows is rejected before the poll too.
        :raises GmgError: if the grill is not lit, or its status cannot be read.

        .. warning::
           UNVERIFIED against hardware - no grill has been sent this command yet.
        """
        validate_profile(profile_id, steps, end_mode, max_grill_temp=MAX_TEMP_F_HIGH)
        state = self.status()
        command = build_profile_command(
            profile_id,
            steps,
            end_mode,
            max_grill_temp=max_grill_temp_for(state["grillType"]),
        )
        power = state["powerState"]
        if power != POWER_STATE_ON:
            raise GmgError(
                f"grill at {self._ip} must be on before a profile can start "
                f"(power state is {POWER_STATE.get(power, power)})"
            )
        return self.send(command)

    def stop_profile(self) -> bytes | None:
        """Stop the running cook profile.

        Returns the raw reply, or ``None`` if none came. As with
        :meth:`start_profile`, neither says whether it worked.

        .. warning::
           UNVERIFIED against hardware - no grill has been sent this command yet,
           and whether the grill stays lit afterwards is unknown.
        """
        return self.send(CODE_PROFILE_STOP)

    # --- transport --------------------------------------------------------

    def send(self, message: bytes, timeout: float = 1) -> bytes | None:
        """Send one UDP datagram and return the reply, or ``None`` on timeout.

        One grill, one conversation at a time - see ``_io_lock``.
        """
        data = None
        with self._io_lock:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                sock.settimeout(timeout)
                sock.sendto(message, (self._ip, UDP_PORT))
                data, _ = sock.recvfrom(1024)
            except socket.timeout:
                _LOGGER.debug("Timeout waiting for %s to answer %s", self._ip, message)
            except OSError as err:
                _LOGGER.debug("Error talking to %s: %s", self._ip, err)
            finally:
                sock.close()

        return data

    def __repr__(self) -> str:
        return f"<Grill {self._serial_number or 'unknown'} at {self._ip}>"
