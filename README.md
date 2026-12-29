# gmg-local

Local UDP client for **Green Mountain Grills** Wi-Fi pellet grills.

No cloud account, no vendor API, no internet. It talks to the grill on your LAN
and nothing else - just delicious data.

```python
from gmg_local import discover

for grill in discover():
    state = grill.status()
    print(grill.serial_number, state["temp"], "F")
```

## Install

```bash
pip install gmg-local
```

Requires Python 3.11+. No dependencies.

## API

| | |
|---|---|
| `discover(timeout=1, ip_bind_address="0.0.0.0", target=None)` | Broadcast for grills. Pass `target` to unicast across VLANs, where broadcast dies at the L2 edge. |
| `Grill.status(retries=5)` | One poll, decoded. Retries on silence **and** on junk. |
| `Grill.last_frame` | The raw bytes of the last reply `status()` accepted, for diagnosis. `None` before the first poll. |
| `Grill.firmware(retries=5)` | The firmware string (`UN!`), verbatim - e.g. `UNJB02SUF0_2.3`. Same retry contract as `status()`. |
| `model_for(firmware)` | Pure. `"Jim Bowie"` for a `JB` firmware prefix, `None` for anything unrecognized. |
| `Grill.set_temp(f)` / `set_temp_probe(f, n)` | Targets, in Fahrenheit. |
| `Grill.max_grill_temp` / `max_grill_temp_for(grill_type)` | The highest grill target allowed: 550 on grill types 1 and 3, otherwise 500; see [below](#bytes-20-23-31-and-35-39-cook-profiles). |
| `Grill.power_on()` / `power_on_cool()` / `power_off()` | Cold smoke is `power_on_cool`. |
| `Grill.start_profile(profile_id, steps, end_mode)` / `stop_profile()` | Start and stop a cook profile. **Writes, not yet tested on a grill**; see [below](#starting-and-stopping-a-profile). |
| `build_profile_command(...)` / `validate_profile(...)` | Pure. The bytes `start_profile` sends, and the limits it checks. |
| `parse_status(frame)` | Pure. No sockets, no clock - testable without a grill. |
| `poll_interval_for(state)` | 10s while cooking, 60s while off. |

## What the status frame contains

A healthy grill answers `UR001!` with **52 bytes**; this library decodes through
byte 33, plus the grill type, profile id and step at 35-39 on legacy-track firmware. Rows
marked *not parsed* are documented here but not returned by `parse_status()`.

Temperatures are **16-bit little-endian pairs**. Reading only the low byte wraps
anything above 255, so a 350 °F grill reports as 94 °F - `u16(94, 1) == 350`.

| offset | field | notes |
|---|---|---|
| 2, 4, 6 | grill temp, probe 1, setpoint | 16-bit LE pairs |
| 8 | API version | |
| 9-15 | stored settings, *inferred* | not parsed; binary, not firmware text; see below |
| 16, 18 | probe 2 temp and setpoint | |
| 20-23 | step time remaining | `stepTimeRemaining`; signed 32-bit LE seconds, `None` for -1; see below |
| 24-27 | warn state | 32-bit LE; GMG's `warningCode`; byte 24 `0x80` is **low pellet**, see below |
| 28 | probe 1 setpoint | |
| 30 | power state | 0 Off, 1 On, 2 Fan, 3 Cold Smoke |
| 31 | profile flag | `grillMode` raw, `profileActive` is `grillMode == 1`; see below |
| 32 | fire state | 0 Default, 1 Off, 2 Startup, 3 Running, 4 Cool Down, 5 Fail, 198 Cold Smoke |
| 33 | **fire state progress** | see below |
| 34 | profile end mode, by name only | not parsed; neither GMG app reads it; see below |
| 35 | grill type | `grillType`; legacy-track firmware only; see below |
| 36-37 | profile id | `profileId`; 16-bit LE; legacy-track firmware only |
| 38-39 | profile step | `profileStep`; 16-bit LE, zero-based; legacy-track firmware only |
| 40 | **undecoded** | zero, except `0x03` on `DB020002_1.2` |
| 41-51 | **firmware text** | ASCII; not parsed; see below |

### Byte 24: low pellet

Bytes 24-27 are GMG's own field, not a community guess: GMG's decompiled
Android app reads them as `mWarnCode`, and GMG's cloud API calls the field
`warningCode`. This library returns it as `warnState`.

**Byte 24 reads `0x80` while the hopper's low pellet sensor is tripped**, so
`warnState` reads 128. This is confirmed on two independent firmware
generations: `UNJB02SUF0_2.3` on the Jim Bowie [below](#captured-frames), and
`UNDB020002_1.2` on the Daniel Boone captured by GitHub user `m3rrym4n`. On the
Jim Bowie, tripping the sensor moved byte 24 from `0x00` to `0x80` and changed
nothing else in the frame. On the Daniel Boone, byte 24 was `0x80` while
tripped and `0x00` after release; the two captures are a matched pair from one
session, with the grill cold and off and the integration disabled. Bytes 25-27
stayed zero.

**It clears itself.** Refilling the hopper returned byte 24 to `0x00`, so it is
the sensor's live state, not a latched alarm, and there is nothing to
acknowledge or reset. That clear was seen with the grill already switched off;
clearing mid cook is expected but not yet observed directly.

An independent 2017 tcpdump capture in
[`Aenima4six2/gmg`](https://github.com/Aenima4six2/gmg) (`doc/decode.txt`), taken
on the older 36-byte frame with the grill off, shows the same thing: byte 24
goes to `0x80` and nothing else changes. Three captures, across nine years and
two frame formats, agree.

**The cloud encodes it differently.** GMG's cloud API reports low pellet as
`warningCode` 2, not 128. The cloud re-encodes the field; on the local wire the
value is `0x80`. A check ported from a cloud client will test the wrong value.

**The other bits are unknown.** The decompiled app names eight warnings:
`FAN_OVERLOADED`, `AUGER_OVERLOADED`, `IGNITOR_OVERLOADED`, `BATTERY_LOW`,
`FAN_DISCONNECTED`, `AUGER_DISCONNECTED`, `IGNITOR_DISCONNECTED` and
`LOW_PELLET`. *Inference:* if those are bit positions in byte 24, in that order,
`LOW_PELLET` is bit 7, which is `0x80`; that is the only reading under which the
names and the observation agree. None of the other seven has been observed, and
public implementations disagree on their values. This library returns
`warnState` raw and names no bits.

### Bytes 41-51: firmware text

Bytes 41-51 hold the grill's `UN!` reply in ASCII, without the leading `UN` and
without the underscore. Every captured frame follows the rule; the Jim Bowie's
was predicted from it before that frame was taken.

| grill | `UN!` reply | bytes 41-51 |
|---|---|---|
| Daniel Boone Prime | `UNDB020002_1.2` | `DB0200021.2` |
| Jim Bowie | `UNJB02SUF0_2.3` | `JB02SUF02.3` |

Both come to exactly 11 characters, the width of the field. This library does
not return it; `Grill.firmware()` reads `UN!` and remains the supported source.
It reads only the track code at bytes 45-46, to decide whether bytes 35-39
can be parsed ([below](#bytes-20-23-31-and-35-39-cook-profiles)).

`gmg` 0.0.4 defines `pelletAlarm1 = 48` and `pelletAlarm2 = 50`, though its own
code never reads them. Those numbers are character positions in a hex string,
carried over from `Aenima4six2/gmg`'s JavaScript client, which reads the frame
as hex. Hex position 48 is byte 24: the labels point at the warn field, where
low pellet does live. Read as byte offsets into a 52-byte frame, as this
table's offsets are, 48 and 50 fall inside the firmware string instead.

### Bytes 20-23, 31 and 35-39: cook profiles

A profile is GMG's programmed multi-step cook: each step sets the grill
temperature and holds it for a time or until a food probe reaches a target.
The grill runs the profile itself once an app uploads it. The status frame
reports where it is.

| offset | key | meaning |
|---|---|---|
| 20-23 | `stepTimeRemaining` | seconds left on the **current step**, or `None` |
| 31 | `grillMode`, `profileActive` | 1 while a profile runs, 0 otherwise |
| 35 | `grillType` | GMG's grill type code; the Jim Bowie reports 3 |
| 36-37 | `profileId` | the number the app gave the profile |
| 38-39 | `profileStep` | the current step, counting from 0 |

**Where this comes from.** The names and offsets come from GMG's own Android
apps, read from their code. The legacy app shows 20-23 as a countdown on the
current step only, so it is the step's time, not the whole profile's. Both apps
treat byte 31 equal to 1 as "profile running". The legacy app reads 35-39 only
from a frame of at least 41 bytes with API version 6 or higher. A shorter reply
reporting API 6 or higher is treated as truncated: `status()` retries it and
`parse_status()` raises. Older firmware keeps the 34-byte minimum.

**Seen live.** A three-step test cook on the maintainer's Jim Bowie
(`UNJB02SUF0_2.3`, API 6, 2026-12-28) confirmed every field: 5 minutes each at
180, 200 and 180 °F, started from GMG's legacy app, ending with Turn Off. Only
`UR001!` was sent from here, about every 90 seconds. The frames are the test
data in `tests/test_captured_frames.py`.

- Byte 31 read 1 from the start of the profile to its end, and 0 before and
  after.
- The profile id read 6 throughout, and the step read 0, 1, then 2. Both
  returned to 0 when the profile ended.
- The grill stepped its own setpoint, 180, 200, 180, with no further commands.
- **The countdown waits for the grill to reach the step's temperature.** Bytes
  20-23 read `ff ff ff ff` (-1) at the start of each step. Each step's timer
  started at 300 seconds once the grill came near its setpoint, and counted
  down from there; between steps it was -1 again.
- At the end, byte 31 went to 0, the id and step went to 0, the countdown went
  to -1, and power state went from 1 (On) to 2 (Fan), which is Turn Off.

**There is no "finished" byte.** A finished profile shows as `profileActive`
going from `True` to `False`. GMG's legacy app infers it the same way. Byte 34
is named `mProfileEnd` in the app and `profileEndMode` in GMG's cloud API, but
neither app reads it, and it stayed 0 through the whole cook.

**Not in the frame:** the number of steps and the profile's name. Only the app
that uploaded the profile knows them.

**Not yet seen:** a food-probe step (GMG's app shows no countdown for one), a
profile stopped early, and pausing, which only GMG's Prime app offers.

**Prime-track firmware is not parsed.** GMG's Prime app reads the profile id,
step and a paused flag one byte earlier, at 35-36, 37-38 and 39. The one
Prime-track frame captured, `DB020002_1.2`, fits that layout: byte 35 is 0 and
a `0x03` sits at byte 40, where the legacy app's frames have the grill type at
35. That frame was taken at rest, so it cannot settle which layout running
profiles use. This library therefore reads 35-39 only when the frame names a
legacy firmware track: bytes 45-46, inside the firmware text, read `SU` or
`WI`, the two tracks GMG's legacy app knows. On Prime-track firmware, digits
sit there (`DB020002` gives `00`), and `grillType`, `profileId` and
`profileStep` are `None`.
Byte 31 and the countdown come before the disagreement and parse on every
firmware.

A Daniel Boone frame on `DB02SUF0_2.3` published with `gmg` 0.0.4 also has its
`0x03` at byte 35, so byte 35 follows the firmware track, not the model.

**The type sets the temperature ceiling.** GMG's legacy app allows a 550 °F
setpoint for grill types 1 and 3 and stops every other type at 500 °F. This
library does the same, and uses 500 °F whenever the type is unknown: before the
first `status()`, and on Prime-track firmware. `Grill.max_grill_temp` gives the
ceiling for the grill as last polled, and `max_grill_temp_for(grill_type)` gives
it for a type. `set_temp()` does not poll, so call `status()` first to go above
500 °F.

Type 3 is confirmed on hardware: in a supervised test the maintainer's Jim Bowie
(`JB02SUF02.3`) accepted `UT550!` and read back a 550 °F setpoint. Type 1 rests
on GMG's app alone.

### Starting and stopping a profile

**These are writes, and they have not been tested on a grill.** The format comes
from the code of GMG's own Android apps (legacy 2.5.5, 2.6.4 and 2.7.3; Prime
1.3.22 and 1.4.0). The tests compare the bytes with that format; no grill has
been sent either command. Reading status never sends them.

```python
from gmg_local import PROFILE_END_KEEP_WARM, ProfileStep

grill.start_profile(
    1,
    [
        ProfileStep(grill_temp=380, minutes=30),
        ProfileStep(grill_temp=380, minutes=32),
        ProfileStep(grill_temp=215, food_temp=193),
    ],
    PROFILE_END_KEEP_WARM,
)
grill.stop_profile()
```

That profile is the legacy app's built-in "Pulled Pork", and is sent as
`US01030003038000000032380000100002151931!`:

| part | digits | value |
|---|---|---|
| `US` | | command |
| profile id | 2 | 0-99 |
| step count | 2 | 1-6 |
| per step: mode | 1 | 0 time, 1 food probe |
| per step: minutes | 4 | 0-1499; `0000` on a food-probe step |
| per step: grill °F | 3 | 150-500, or 150-550 on grill types 1 and 3 |
| per step: food target °F | 3 | 100-250 or 0; `000` on a time step |
| end mode | 1 | 0 Turn Off, 1 Keep Warm |
| `!` | | terminator |

The limits are the ones GMG's legacy app enforces. Anything outside them raises
`ValueError` and the profile is not sent. So does a step given neither `minutes` nor
`food_temp`. An explicit `minutes=0` time step is allowed, but what the grill
does with one is unverified. `stop_profile()` sends `UQ!`.

- **The grill must be on.** `start_profile()` polls the status first and raises
  `GmgError` unless power state is 1 (On), as GMG's app does.
- **A reply is not proof.** Both methods return the grill's raw reply, or `None`
  if none came. GMG's legacy app treats `OK` or `ok` as success, but
  no real reply has been captured.
  Confirm with `profileActive` from a later `status()`.

### Bytes 9-15: probably stored settings (inference)

Bytes 9-15 read `0b 14 32 19 19 19 19` on the Daniel Boone Prime and
`0c 14 32 16 19 15 19` on the Jim Bowie. The Jim Bowie's seven bytes are
identical, byte for byte, to a reading of the same grill 87 days earlier
(2026-07-30). They are binary, not firmware text, and they do not advance, so
they are not a clock or a counter.

*Inference, not a confirmed reading:*
[`facultymatt/gmg-js`](https://github.com/facultymatt/gmg-js) decodes them as a
stored settings block: byte 9 carries pizza mode and a mode code, byte 10 the
grill temperature adjust, and bytes 12-15 the probe adjusts. The adjusts are
stored with a bias, so a raw 20 (`0x14`) means zero for the grill and 25
(`0x19`) means zero for a probe. That fits the bytes never changing, and it
fits both grills reading `0x14` at byte 10. Nobody has yet changed a setting
and watched these bytes move.

### Captured frames

Four genuine full frames from two grills, all taken with the grill off. Read at
the documented offsets, every decoded field lands on a plausible value for a
grill that is switched off. The frames from the 2026-12-28 test cook are in
`tests/test_captured_frames.py`.

#### Daniel Boone Prime

Captured by **m3rrym4n** and posted in
[y3klab/gmg-ha#2](https://github.com/y3klab/gmg-ha/issues/2).

- **Grill:** Green Mountain Grills Daniel Boone Prime WiFi
- **Firmware:** `UNDB020002_1.2` (`UN!` reply)
- **Date:** 2026-10-18
- **Conditions:** grill off after a cook, no other client connected (Home
  Assistant integration disabled, phone app uninstalled). 29 replies to
  `UR001!` at 5 second intervals, all 52 bytes and byte-identical.

```
offset  0: 55 52 43 00 59 02 96 00 05 0b 14 32 19 19 19 19
offset 16: 59 02 00 00 ff ff ff ff 00 00 00 00 00 00 00 00
offset 32: 01 00 00 00 00 00 00 00 03 44 42 30 32 30 30 30
offset 48: 32 31 2e 32
```

Grill temp 67, setpoint 150, API version 5, warn state 0, probe setpoints 0,
power state 0 (Off), fire state 1 (Off), fire state progress 0. Power Off
alongside fire state Off, not Default, after a cook is consistent with the
enumerations above.

Low pellet sensor captures from the same grill, taken together in a separate
session from the 2026-10-18 capture above, with the grill cold and off, the
integration disabled, and the hopper sensor held tripped for about two minutes:

- **Tripped:**
```
55 52 45 00 59 02 96 00 05 0b 14 32 19 19 19 19 59 02 00 00 ff ff ff ff 80 00 00 00 00 00 00 00 01 00 00 00 00 00 00 00 03 44 42 30 32 30 30 30 32 31 2e 32
```
- **Clear:**
```
55 52 46 00 59 02 96 00 05 0b 14 32 19 19 19 19 59 02 00 00 ff ff ff ff 00 00 00 00 00 00 00 00 01 00 00 00 00 00 00 00 03 44 42 30 32 30 30 30 32 31 2e 32
```

The only differences are byte 24 and the grill temperature in bytes 2 and 3:
69 F in the tripped frame and 70 F in the clear frame.

#### Jim Bowie

Captured from the maintainer's own grill.

- **Grill:** Green Mountain Grills Jim Bowie
- **Firmware:** `UNJB02SUF0_2.3` (`UN!` reply, read in the same session)
- **Date:** 2026-10-25
- **Conditions:** grill off.

```
offset  0: 55 52 55 00 5f 02 96 00 06 0c 14 32 16 19 15 19
offset 16: 61 02 00 00 ff ff ff ff 00 00 00 00 00 00 00 00
offset 32: 01 00 00 03 00 00 00 00 00 4a 42 30 32 53 55 46
offset 48: 30 32 2e 33
```

Grill temp 85, setpoint 150 (kept while off), API version 6, warn state 0,
probe setpoints 0, power state 0 (Off), fire state 1 (Off), fire state progress
0.

**Unplugged probes report a per-unit value, not one sentinel.** With nothing
plugged in, the Daniel Boone Prime reads **601** on both probes, and the Jim
Bowie reads **607** on probe 1 and **609** on probe 2 in the same frame. Other
implementations record 557, 601 and 608. The number is an open-circuit reading
that differs between grills and between the probe sockets of one grill. This
library returns the raw value and treats no number specially.

### Byte 33

Emitted as `fireStatePercentage`. GMG's own cloud API names this field
**`fireStateProgress`**, paired with `fireState`.

It is a four-step progress marker through *whatever fire state the grill is
currently in*. Across a full instrumented cycle it ran `25 → 50 → 75 → 100`
during Startup, hitting 100 at the exact second the grill switched to Running,
then `75 → 50 → 0` through Cool Down, hitting 0 as the fan stopped.

Two readings are ruled out by that data:

- **Not a startup-stage index.** A stage counter does not run backwards.
- **Not a pellet-hopper level.** A hopper does not fill during ignition and
  empty when the fan stops. One public implementation labels it `hopper_pct`
  and ships it as a pellet gauge; it reads 100% on a hot grill and 0% on a cold
  one.

**What each 25% step physically means is unknown**, and is not in the packet.
Display the step number; do not invent labels.

## Things the hardware does that will surprise you

- **Probe writes are silently discarded while the grill is off.** Write 203, read
  back 0. No error, no acknowledgement.
- **The grill serves one client at a time.** Concurrent conversations lose
  messages, so all I/O here is serialized behind a lock.
- **Short datagrams happen.** They are a transport artifact, not data. Parsing
  one either raises or invents fields; this library retries instead.
- **Temperature keeps rising after the fire is cut** - roughly 18 °F over a
  minute in one observed shutdown.

## Tests

```bash
pip install -e ".[dev]" && pytest
```

The fixtures are **reconstructed** - real decoded observations re-encoded at the
documented offsets - not captured frames. They prove the parser is self-consistent
with observed behavior, not that the offsets are correct. Offsets are
corroborated across four independent implementations.

`tests/test_captured_frames.py` is the exception: it holds genuine frames byte
for byte, from the 2026-12-28 test cook and from the captures
[above](#captured-frames).

## Credits

Inspired by
[`jwhitby91/gmg_home_assistant`](https://github.com/jwhitby91/gmg_home_assistant)
by **Jason (jwhitby91)** - the work that first connected my Green Mountain Grill
with Home Assistant - and rewritten from scratch here. Protocol cross-checked against
[`brandenco/green-mountain-grill`](https://github.com/brandenco/green-mountain-grill)
and **Christopher McKay's** `gmg` on PyPI. The first real full-frame capture is
**m3rrym4n's**, from
[y3klab/gmg-ha#2](https://github.com/y3klab/gmg-ha/issues/2). The low pellet
value was first recorded in
[`Aenima4six2/gmg`](https://github.com/Aenima4six2/gmg)'s 2017 capture, and GMG's
own field names come from the decompiled app code published in
[`FeatherKing/grillsrv`](https://github.com/FeatherKing/grillsrv).
