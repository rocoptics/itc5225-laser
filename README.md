# ITC5225 Laser Controller

Python/PyVISA control for a Thorlabs ITC5225 laser current and temperature controller over USB.

The program:

1. Switches the laser output off.
2. Selects laser constant-current mode.
3. Sets and verifies a **0.078 A** current limit.
4. Sets and verifies a **0.010 A** current setpoint.
5. Sets and verifies a **25 °C** TEC temperature setpoint.
6. Enables the TEC output.
7. Waits until the measured temperature is within the TEC temperature protection window of 25 °C.
8. Enables the laser output.
9. Keeps the laser on for **10 s**.
10. Switches both the laser and TEC outputs off.

Current is set directly; there is no current ramp-up or ramp-down.

## Repository contents

- `itc5225.py` — reusable PyVISA driver for the ITC5225.
- `itc5225_cli.py` — command-line program and recovery/readback utilities.
- `doc/ITC5225_SCPI_Programmers_Reference_V1.1.116.html` — vendor SCPI command reference.

## Requirements

- Python 3.9 or newer.
- PyVISA.
- A VISA backend:
  - **NI-VISA** (recommended for USB USBTMC), or
  - **pyvisa-py** (pure-Python backend).
- USB access to the ITC5225.

Install PyVISA:

```bash
python3 -m pip install pyvisa
```

Then install either NI-VISA or the pure-Python backend:

```bash
python3 -m pip install pyvisa-py
```

On Linux, `pyvisa-py` USB access may also require libusb and appropriate udev permissions.

## Finding the instrument

List the USB VISA resources:

```bash
python3 itc5225_cli.py --list
```

Example:

```text
USB0::0x1313::0x8281::M01299293::INSTR
```

The program defaults to:

```text
USB0::0x1313::0x8281::M01299293::INSTR
```

Use `--resource` if your serial number/resource differs.

## Normal run

```bash
python3 itc5225_cli.py
```

Example output:

```text
Used device: Thorlabs,ITC5225,...,...
Operating mode verified: CURR
Current limit verified: 0.078000 A
Current setpoint verified: 0.010000 A
Temperature setpoint verified: 25.000 C
TEC output is ON.
Waiting for the TEC to reach the temperature setpoint...
  TEC temperature: 24.750 C (target 25.000 +/- 0.500 C)
Temperature within accepted range: 24.750 C
Laser output is ON. Keeping it on for 10 s...
Measured LD current: 0.010000 A
Laser output is OFF.
TEC output is OFF.
```

Both outputs are switched off when the program exits, including on Ctrl+C or an error.

## Options

| Option | Description |
| --- | --- |
| `--resource RESOURCE` | VISA resource string for the ITC5225. |
| `--on-time SECONDS` | Time to keep the laser on. Default: `10`. |
| `--read` | Print current settings and measurements without changing anything. |
| `--off` | Switch the laser and TEC outputs off and exit. |
| `--list` | List USB VISA resources and exit. |
| `-h`, `--help` | Show help. |

`--read`, `--off`, and `--list` are mutually exclusive.

Examples:

```bash
python3 itc5225_cli.py --on-time 30
python3 itc5225_cli.py --resource 'USB0::0x1313::0x8281::M01299293::INSTR'
```

## Read current state

```bash
python3 itc5225_cli.py --read
```

This only queries the instrument and does not change any state.

Example:

```text
Used device: Thorlabs,ITC5225,...,...
Laser output: ON
Laser mode: CURR
Current limit: 0.078000 A
Current setpoint: 0.010000 A
Measured LD current: 0.009900 A
TEC output: ON
TEC mode: TEMP
Temperature unit: C
TEC temperature window: 0.500 C
Temperature setpoint: 25.000 C
Measured temperature: 24.750 C
```

If an individual value cannot be read, that field is printed as `<unavailable: ...>` and the remaining values are still shown.

## Recovery: switch everything off

```bash
python3 itc5225_cli.py --off
```

This switches **both** the laser and TEC outputs off and verifies each state. It attempts both outputs even if one fails, then reports any SCPI errors.

Use this after a lost connection, a closed terminal, a killed process, or any case where the normal shutdown did not run. Once the USB connection is available again, run `--off` to force the safe state.

Example:

```text
Laser output is OFF.
TEC output is OFF.
```

## Temperature stabilization

The program uses the instrument's TEC temperature protection window as the acceptance range:

```text
SENSe2:TEMPerature:PROTection:WINDow?
```

It waits until:

```text
abs(measured_temperature - 25.0) <= protection_window
```

If the window cannot be read or is not positive, a fallback of **0.5 °C** is used.

Defaults:

- Temperature timeout: **180 s**
- Poll interval: **0.5 s**
- Progress report interval: **2 s**

If the temperature does not settle within the timeout, the program raises an error and the shutdown block turns both outputs off.

## Configuration

Edit the constants at the top of `itc5225_cli.py`:

| Constant | Default | Meaning |
| --- | --- | --- |
| `DEFAULT_RESOURCE` | `USB0::0x1313::0x8281::M01299293::INSTR` | Default VISA resource. |
| `CURRENT_LIMIT_A` | `0.078` | Laser current limit in ampere. |
| `CURRENT_SETPOINT_A` | `0.010` | Laser current setpoint in ampere. |
| `TEMPERATURE_C` | `25.0` | TEC temperature setpoint in °C. |
| `TEMPERATURE_TIMEOUT_S` | `180.0` | Maximum temperature settling time. |
| `TEMPERATURE_POLL_S` | `0.5` | Temperature polling interval. |
| `TEMPERATURE_REPORT_INTERVAL_S` | `2.0` | Progress report interval. |
| `ON_TIME_S` | `10.0` | Laser on time. |

Driver tolerances are defined near the top of `itc5225.py`:

- `DEFAULT_CURRENT_TOLERANCE_A = 1e-4` A (0.1 mA)
- `DEFAULT_TEMPERATURE_TOLERANCE_C = 0.1` °C

## Using the driver directly

```python
from itc5225 import ITC5225

RESOURCE = "USB0::0x1313::0x8281::M01299293::INSTR"

laser = ITC5225(RESOURCE)
try:
    print(laser.idn())

    laser.set_current_mode()
    laser.set_current_limit(0.078)
    laser.set_current_setpoint(0.010)

    laser.set_temperature(25.0)
    laser.enable_tec()
    print("Temperature:", laser.wait_for_temperature(25.0))

    laser.enable_laser()
    # ... use the laser ...
finally:
    laser.disable_laser()
    laser.disable_tec()
    laser.close()
```

The driver does not print anything; the CLI handles user-facing output.

## Safety notes

- The laser output is enabled only after the current limit, current setpoint, TEC setpoint, and measured temperature have been verified.
- There is intentionally no current ramping. Setpoints are applied directly.
- The TEC output is enabled before the laser output and switched off during shutdown.
- Both outputs are switched off in the `finally` path.
- If the process was killed or the terminal closed before cleanup, use `--off`.
- Do not leave a laser unattended without appropriate hardware interlocks and safety measures.

## Troubleshooting

### `Could not locate a VISA implementation`

Install NI-VISA or:

```bash
python3 -m pip install pyvisa-py
```

### `--list` shows no USB resources

- Check the USB cable and power.
- Check that the VISA backend is installed.
- On Linux, check USB permissions/udev rules.
- Close other software that may hold the VISA session.

### `VI_ERROR_TMO` or resource-not-found errors

- Confirm the resource string with `--list`.
- Confirm another process is not using the instrument.
- Check that the backend supports the USB interface.

### Temperature wait times out

- Verify the TEC is connected and the temperature sensor is working.
- Check the TEC temperature protection window and temperature setpoint.
- Increase `TEMPERATURE_TIMEOUT_S` if the thermal load is large.
- For testing, a wider acceptance window or a shorter timeout can be used, but the safety implications should be considered.

### SCPI errors

The CLI prints the instrument error queue. Use `--read` to inspect state and `--off` to force both outputs off. Consult the SCPI reference in `doc/` for command details.

## Hardware verification status

The code has been exercised with mock instruments and a simulated PyVISA TCP transport. It has not been verified against a physical ITC5225 in this repository. Before relying on it, verify:

- the exact USB resource string,
- USB permissions and backend selection,
- command acceptance and read-back resolution,
- TEC protection-window behavior and settling time,
- correct shutdown of both outputs.
