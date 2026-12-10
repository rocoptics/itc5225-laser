# ITC5225 Laser Controller

Python/PyVISA control for a Thorlabs ITC5225 laser current and temperature controller over USB.

The program runs an interactive workflow:

1. Lists the available USB VISA resources and asks which device to use.
2. Leaves the TEC output on if it is already enabled, otherwise turns it on. Sets and verifies a **25 °C** TEC temperature setpoint and waits until the measured temperature is within the TEC temperature protection window.
3. Shows the configured **current limit without changing it**, then asks for a **current setpoint** that does not exceed that limit and a **laser on time** in seconds.
4. Shows the configuration and asks for confirmation:
   - **N** switches the laser off and exits. The TEC output is left on.
   - **Y** applies the current setpoint and enables the laser. The current limit is not changed.
5. Monitors the measured temperature and current every **2 s** for the requested on time. When the timer expires, or on **Ctrl+C**, the laser is switched off and the program exits. The TEC output is left on.

Current is set directly; there is no current ramp-up or ramp-down.

## Repository contents

- `itc5225.py` — reusable PyVISA driver for the ITC5225.
- `itc5225_cli.py` — interactive command-line program and recovery/readback utilities.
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

The interactive run, `--read`, and `--off` also list the available devices and let you select one by number. If no USB devices are found, they report that and exit.

If your instrument is not found:

- Check the USB cable and power.
- Check that the VISA backend is installed.
- On Linux, check USB permissions/udev rules.
- Close other software that may hold the VISA session.

## Interactive run

```bash
python3 itc5225_cli.py
```

Example output:

```text
Available VISA devices:
  1. USB0::0x1313::0x8281::M01299293::INSTR
Select a device [1-1] (empty to quit): 1
Used device: Thorlabs,ITC5225,...,...
Operating mode verified: CURR
Temperature setpoint verified: 25.000 C
TEC output is ON.
Waiting for the TEC to reach the temperature setpoint...
  TEC temperature: 24.750 C (target 25.000 +/- 0.500 C)
Temperature within accepted range: 24.750 C
Current limit (not changed): 0.078000 A
Current setpoint in ampere [0.01]: 0.010
Laser on time in seconds [10]: 10

Configuration:
  Current limit:     0.078000 A (not changed)
  Current setpoint:  0.010000 A
  Temperature:       25.000 C
  Laser on time:     10 s
  Laser mode:        constant current
  TEC output:        ON

Confirm these settings and enable the laser? (Y/N): Y
Current setpoint verified: 0.010000 A
Laser output is ON.
Monitoring every 2 s for 10 s. Press Ctrl+C to stop.
14:32:05  Temperature: 25.010 C  Current: 0.010000 A
14:32:07  Temperature: 25.012 C  Current: 0.010000 A
14:32:09  Temperature: 25.011 C  Current: 0.010000 A
...
Laser output is OFF.
```

The TEC output remains on after the program exits. Use `--off` to switch both outputs off.

Pressing Enter at the current setpoint or on-time prompt accepts the shown default. A setpoint greater than the configured current limit is rejected and the setpoint is asked again. The current setpoint is not written if the instrument already reports the same value.

The TEC operating mode is not queried or changed via SCPI on this firmware. Verify Constant Temperature mode on the front panel.

The laser output is switched off when the program exits, including on Ctrl+C, an error, or a rejected configuration. The TEC output is left on; `--off` switches both outputs off.

Use `--resource` to skip the interactive device selection:

```bash
python3 itc5225_cli.py --resource 'USB0::0x1313::0x8281::M01299293::INSTR'
```

## Options

| Option | Description |
| --- | --- |
| `--resource RESOURCE` | VISA resource string; skips the interactive device selection. |
| `--read` | Print current settings and measurements without changing anything. |
| `--off` | Switch the laser and TEC outputs off and exit. |
| `--list` | List USB VISA resources and exit. |
| `-h`, `--help` | Show help. |

`--read`, `--off`, and `--list` are mutually exclusive.

Without `--resource`, `--read` and `--off` list the available devices and ask you to select one, just like the interactive run.

Pass `--resource` to `--read` or `--off` if your serial number/resource differs or to skip the selection prompt.

## Read current state

```bash
python3 itc5225_cli.py --read
```

This lists the available USB VISA resources, prompts for a device, and then queries it without changing any state. If no devices are found, it reports that and exits.

To skip the selection prompt, pass `--resource`.

Example:

```text
Available VISA devices:
  1. USB0::0x1313::0x8281::M01299293::INSTR
Select a device [1-1] (empty to quit): 1
Used device: Thorlabs,ITC5225,...,...
Laser output: ON
Laser mode: CURR
Current limit: 0.078000 A
Current setpoint: 0.010000 A
Measured LD current: 0.009900 A
TEC output: ON
Temperature unit: C
TEC temperature window: 0.500 C
Temperature setpoint: 25.000 C
Measured temperature: 24.750 C
```

The TEC operating mode is intentionally not queried: the tested firmware does not respond to the TEC mode command. Verify Constant Temperature mode on the front panel.

If an individual value cannot be read, that field is printed as `<unavailable: ...>` and the remaining values are still shown.

## Recovery: switch everything off

```bash
python3 itc5225_cli.py --off
```

This lists the available USB VISA resources, prompts for a device, and switches **both** the laser and TEC outputs off. It verifies each state, attempts both outputs even if one fails, then reports any SCPI errors. If no devices are found, it reports that and exits.

Use this after a lost connection, a closed terminal, a killed process, or any case where the normal shutdown did not run. Once the USB connection is available again, run `--off` to force the safe state. To skip the selection prompt, pass `--resource`.

Example:

```text
Available VISA devices:
  1. USB0::0x1313::0x8281::M01299293::INSTR
Select a device [1-1] (empty to quit): 1
Laser output is OFF.
TEC output is OFF.
```

## Temperature stabilization

The program always uses **25 °C**; the temperature is not configurable from the command line.

It uses the instrument's TEC temperature protection window as the acceptance range:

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

If the temperature does not settle within the timeout, the program raises an error and the shutdown block turns the laser output off. The TEC output is left on.

## Monitoring

After confirmation, the laser is enabled and the program prints the measured TEC temperature and laser current every **2 s**. Monitoring stops after the requested laser on time or on Ctrl+C. The shutdown path switches the laser off and leaves the TEC output on.

## Configuration

Edit the constants at the top of `itc5225_cli.py`:

| Constant | Default | Meaning |
| --- | --- | --- |
| `CURRENT_SETPOINT_A` | `0.010` | Default current setpoint prompt value in ampere. |
| `DEFAULT_ON_TIME_S` | `10.0` | Default laser on-time prompt value in seconds. |
| `TEMPERATURE_C` | `25.0` | TEC temperature setpoint in °C. |
| `TEMPERATURE_TIMEOUT_S` | `180.0` | Maximum temperature settling time. |
| `TEMPERATURE_POLL_S` | `0.5` | Temperature polling interval. |
| `TEMPERATURE_REPORT_INTERVAL_S` | `2.0` | Temperature progress report interval. |
| `MONITOR_INTERVAL_S` | `2.0` | Temperature/current monitoring interval. |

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
    print("Current limit:", laser.get_current_limit())
    laser.set_current_setpoint(0.010)

    laser.set_temperature(25.0)
    laser.enable_tec()
    print("Temperature:", laser.wait_for_temperature(25.0))

    laser.enable_laser()
    # ... use the laser ...
finally:
    laser.disable_laser()
    laser.close()
```

The driver does not print anything; the CLI handles user-facing output.

## Safety notes

- The laser output is enabled only after the current setpoint, TEC setpoint, and measured temperature have been verified. The current limit is read and displayed but is not changed by the program.
- The program reads the controller's switch-on delay (`OUTPut1:DELay?`) and polls `OUTPut1:STATe?` until the output reports ON. The laser on-time timer starts at that point, so the configured safety margin is not added to the requested on time.
- A current setpoint greater than the configured current limit is rejected before anything is applied.
- There is intentionally no current ramping. Setpoints are applied directly.
- The TEC output is enabled before the laser output if it is not already on, and is left on during shutdown.
- Only the laser output is switched off in the normal `finally` path, including on Ctrl+C. Use `--off` to switch both outputs off.
- If the process was killed or the terminal closed before cleanup, use `--off`.
- Do not leave a laser unattended without appropriate hardware interlocks and safety measures.

## Troubleshooting

### `Could not locate a VISA implementation`

Install NI-VISA or:

```bash
python3 -m pip install pyvisa-py
```

### No USB resources are listed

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
- correct shutdown of the laser output, TEC retention, and explicit `--off` shutdown of both outputs.
