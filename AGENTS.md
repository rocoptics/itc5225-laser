# AGENTS.md

Guidance for agents working on this repository.

## Project purpose

Python/PyVISA control for a Thorlabs ITC5225 laser current and temperature controller connected over USB. The repository contains a reusable SCPI driver (`itc5225.py`) and a command-line program (`itc5225_cli.py`).

Layout:

- `itc5225.py` — reusable `ITC5225` driver class and helper functions.
- `itc5225_cli.py` — runnable setup/laser-on/laser-off sequence, `--read`, `--off`, and `--list`.
- `doc/ITC5225_SCPI_Programmers_Reference_V1.1.116.html` — vendor SCPI reference used to implement the commands.

## Instrument channels

- LDC (laser diode controller) = channel **1**.
- TEC (thermoelectric controller) = channel **2**.
- Example USB resource: `USB0::0x1313::0x8281::M01299293::INSTR`.
- Use the SCPI reference for command syntax. Commands are written in long form in the driver.

## Behavior that must be preserved unless the user explicitly asks otherwise

- **No current ramping.** The user explicitly decided that ramping up/down is not needed for this laser.
  - Do not reintroduce `ramp_current`, `change_current`, or ramp-based shutdown.
  - Current is changed directly with `set_current_setpoint()`. The CLI does not change the current limit.
- Normal CLI sequence (interactive):
  1. List the available USB VISA resources and let the user select one by
     number. If none are available, report it and exit.
  2. Switch laser output off.
  3. Select LDC constant-current mode and verify it.
  4. Set the TEC temperature unit to Celsius and the setpoint to **25 °C**.
  5. Verify on the front panel that the TEC is in Constant Temperature mode.
     If the TEC output is off, enable it and verify it is on; if it is
     already on, leave it on.
  6. Wait until the measured TEC temperature is within the TEC temperature
     protection window of 25 °C. Fall back to a 0.5 °C window if the
     instrument window is unavailable or non-positive. Default timeout:
     180 s; poll interval: 0.5 s.
  7. Verify no SCPI errors and that the TEC output is still on.
  8. Read and display the current limit without changing it, then prompt for
     a current setpoint (rejecting any setpoint greater than that limit) and
     a laser on time in seconds.
  9. Show the configuration and ask for confirmation. **N** switches the
     laser off and exits; **Y** applies the current setpoint and enables
     the laser. Read `OUTPut1:DELay?`, poll `OUTPut1:STATe?` until it reports
     ON, and start the on-time timer only then. Use the delay plus a safety
     margin as the polling timeout.
 10. Monitor the measured temperature and current every **2 s** for the
     requested on time. When the timer expires or Ctrl+C is pressed, switch
     the laser off and exit. The TEC output stays on.
- Temperature is hardcoded to **25 °C**. The user explicitly said not to expose a temperature CLI parameter for now.
- The current limit is read from the instrument and displayed, but never
  written by the CLI. The current setpoint prompt uses `CURRENT_SETPOINT_A`
  (0.010) as its default. There is no `--on-time` option anymore.
- `set_current_setpoint()` and `set_temperature()` read the existing value
  first and skip the write when it already matches within tolerance.
- **Do not send `SOUR2:FUNC:MODE`, `SOURce2:FUNCtion:MODE`, or any other TEC
  mode command, not even as a capability probe.** Firmware `1.0.6.380` times
  out on it. The TEC mode must be verified on the front panel.
- `--read` is read-only: it must not change outputs, modes, setpoints, or units. It lists the available USB devices, prompts for a selection, and prints current settings and measurements. Pass `--resource` to skip the prompt.
- `--off` is a recovery command. It lists the available USB devices, prompts for a selection, switches **both** the laser and TEC outputs off, attempts both even if one fails, and is intended for use after a lost connection, Ctrl+C, closed terminal, or killed process. Pass `--resource` to skip the prompt.
- `--read`, `--off`, and `--list` are mutually exclusive CLI actions.
- The laser output is enabled only after settings are verified and the temperature is within the accepted range.
- Normal shutdown disables **only the laser output**. The TEC output is left on, even on Ctrl+C or an error.
- `--off` is the only action that disables both outputs. Use it after a lost connection, a closed terminal, a killed process, or when the TEC must be switched off.

## Validation and error handling

- Current read-back tolerance: `DEFAULT_CURRENT_TOLERANCE_A = 1e-4` A (0.1 mA).
- Temperature setpoint read-back tolerance: `DEFAULT_TEMPERATURE_TOLERANCE_C = 0.1` °C.
- Set-point methods raise `ITC5225Error` if the read-back differs.
- The SCPI error queue is drained with `SYSTem:ERRor?` and checked with `assert_no_errors()`.
- `wait_for_temperature()` raises `ITC5225Error` on timeout with the last measurement in the message.
- Keep per-field `--read` failures non-fatal; report `<unavailable: ...>` for that field and continue.

## Measurement commands

- Laser current setpoint: `SOURce1:CURRent?`
- Laser current limit: `SOURce1:CURRent:LIMit?`
- Measured laser current: `MEASure1:CURRent1?`
- TEC temperature setpoint: `SOURce2:TEMPerature?`
- Measured TEC temperature: `MEASure2:TEMPerature?`
- TEC temperature protection window: `SENSe2:TEMPerature:PROTection:WINDow?`
- Output states: `OUTPut1:STATe?` / `OUTPut2:STATe?`
- LDC mode: `SOURce1:FUNCtion:MODE?`
- Temperature unit: `UNIT2:TEMP?`

## Implementation conventions

- Keep the driver reusable: no printing in `itc5225.py`; printing belongs in the CLI.
- Use type hints and existing exception types.
- Put user-tunable CLI constants at the top of `itc5225_cli.py`.
- Keep README usage in sync with actual CLI options and behavior.
- Do not add generated files such as `__pycache__`, `.pyc`, or temporary test artifacts.
- Do not commit or install packages into the user's environment without permission.

## Environment and testing notes

- The development environment is Anaconda Python 3.13.11 with PyVISA 1.16.2.
- PyVISA alone is not sufficient: a VISA backend is required. The base environment previously reported no backend. Use NI-VISA or install `pyvisa-py`.
- Code was exercised with mock instruments and with a temporary `pyvisa-py` backend plus a local TCP/IP SCPI simulator. No real ITC5225 hardware was available.
- Real-hardware verification is still required for:
  - exact USB resource string and permissions,
  - instrument acceptance of every command and SCPI long form,
  - actual read-back resolution,
  - TEC protection-window behavior and settling time.
- Useful commands:
  - `python3 itc5225_cli.py --list`
  - `python3 itc5225_cli.py --read`
  - `python3 itc5225_cli.py --off`
  - `python3 itc5225_cli.py`
- There is currently no committed automated test suite. Do not claim real hardware was tested.
