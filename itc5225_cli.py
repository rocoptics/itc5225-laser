#!/usr/bin/env python3
"""Switch an ITC5225 laser on for 10 s with verified, safe settings.

Sequence:
  1. Connect to the controller over USB.
  2. Switch the output off to start from a known-safe state.
  3. Select constant-current mode and verify it.
  4. Set and read back a 0.078 A current limit and a 0.010 A setpoint.
  5. Set and read back the TEC temperature setpoint at 25 degC.
  6. Enable the TEC output and verify that it is on.
  7. Wait until the measured temperature is within the TEC temperature
     protection window of the setpoint.
  8. Enable the laser output and verify that it is on.
  9. Keep the laser on for 10 s.
 10. Switch the laser and TEC outputs off. This also happens if an error
     or Ctrl+C interrupts the program.

Run ``python3 itc5225_cli.py --list`` to show the USB VISA resources.
Run ``python3 itc5225_cli.py --read`` to print the current settings and
measurements without changing any instrument state.
Run ``python3 itc5225_cli.py --off`` to switch the laser and TEC outputs off.
"""

from __future__ import annotations

import argparse
import sys
import time

from itc5225 import (
    ITC5225,
    ITC5225Error,
    LDC_CHANNEL,
    TEC_CHANNEL,
    list_usb_resources,
)

# 'USB0...' can be found with --list or rm.list_resources().
DEFAULT_RESOURCE = "USB0::0x1313::0x8281::M01299293::INSTR"

CURRENT_LIMIT_A = 0.078
CURRENT_SETPOINT_A = 0.010
TEMPERATURE_C = 25.0
TEMPERATURE_TIMEOUT_S = 180.0
TEMPERATURE_POLL_S = 0.5
TEMPERATURE_REPORT_INTERVAL_S = 2.0
ON_TIME_S = 10.0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--resource",
        default=DEFAULT_RESOURCE,
        help=f"VISA USB resource string (default: {DEFAULT_RESOURCE})",
    )
    parser.add_argument(
        "--on-time",
        type=float,
        default=ON_TIME_S,
        help=f"seconds to keep the laser on (default: {ON_TIME_S:g})",
    )
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--read",
        action="store_true",
        help="read current settings and measurements, then exit",
    )
    action.add_argument(
        "--off",
        action="store_true",
        help="switch the laser and TEC outputs off, then exit",
    )
    action.add_argument(
        "--list",
        action="store_true",
        help="list USB VISA resources and exit",
    )
    return parser.parse_args()


def switch_off(laser: ITC5225) -> None:
    """Switch both outputs off, attempting both even if one fails."""
    errors = []
    for label, action in (
        ("Laser", laser.disable_laser),
        ("TEC", laser.disable_tec),
    ):
        try:
            action()
        except Exception as exc:
            errors.append(f"{label} output: {exc}")
        else:
            print(f"{label} output is OFF.")
    if errors:
        raise ITC5225Error("; ".join(errors))


def read_status(laser: ITC5225) -> None:
    """Print the current settings and measurements without changing anything."""
    print(f"Used device: {laser.idn()}")

    def show(label: str, getter, formatter: str = "{}") -> None:
        try:
            value = getter()
        except Exception as exc:
            print(f"{label}: <unavailable: {exc}>")
        else:
            print(f"{label}: {formatter.format(value)}")

    show(
        "Laser output",
        lambda: "ON" if laser.get_output(LDC_CHANNEL) else "OFF",
    )
    show("Laser mode", laser.get_operating_mode)
    show("Current limit", laser.get_current_limit, "{:.6f} A")
    show("Current setpoint", laser.get_current_setpoint, "{:.6f} A")
    show("Measured LD current", laser.measure_ld_current, "{:.6f} A")

    show(
        "TEC output",
        lambda: "ON" if laser.get_output(TEC_CHANNEL) else "OFF",
    )
    show("TEC mode", laser.get_temperature_mode)

    try:
        unit = laser.get_temperature_unit()
    except Exception as exc:
        unit = "?"
        print(f"Temperature unit: <unavailable: {exc}>")
    else:
        print(f"Temperature unit: {unit}")

    show(
        "TEC temperature window",
        lambda: f"{laser.get_temperature_protection_window():.3f} {unit}",
    )
    show(
        "Temperature setpoint",
        lambda: f"{laser.get_temperature_setpoint():.3f} {unit}",
    )
    show(
        "Measured temperature",
        lambda: f"{laser.measure_temperature():.3f} {unit}",
    )


def run(laser: ITC5225, on_time_s: float) -> None:
    print(f"Used device: {laser.idn()}")

    if CURRENT_SETPOINT_A > CURRENT_LIMIT_A:
        raise ITC5225Error(
            f"Unsafe configuration: setpoint {CURRENT_SETPOINT_A} A exceeds "
            f"current limit {CURRENT_LIMIT_A} A"
        )

    # A previous run may have left the output on: start from a safe state.
    laser.disable_laser()
    stale_errors = laser.read_errors()
    if stale_errors:
        print(f"Discarded stale SCPI error(s): {'; '.join(stale_errors)}")

    mode = laser.set_current_mode()
    print(f"Operating mode verified: {mode}")

    limit = laser.set_current_limit(CURRENT_LIMIT_A)
    print(f"Current limit verified: {limit:.6f} A")

    setpoint = laser.set_current_setpoint(CURRENT_SETPOINT_A)
    print(f"Current setpoint verified: {setpoint:.6f} A")

    temperature = laser.set_temperature(TEMPERATURE_C)
    print(f"Temperature setpoint verified: {temperature:.3f} C")
    laser.assert_no_errors()

    laser.enable_tec()
    print("TEC output is ON.")
    laser.assert_no_errors()

    last_report = 0.0

    def report_temperature(measured: float, tolerance: float) -> None:
        nonlocal last_report
        now = time.monotonic()
        if now - last_report >= TEMPERATURE_REPORT_INTERVAL_S:
            print(
                f"  TEC temperature: {measured:.3f} C "
                f"(target {TEMPERATURE_C:.3f} +/- {tolerance:.3f} C)"
            )
            last_report = now

    print("Waiting for the TEC to reach the temperature setpoint...")
    measured_temperature = laser.wait_for_temperature(
        TEMPERATURE_C,
        timeout_s=TEMPERATURE_TIMEOUT_S,
        poll_s=TEMPERATURE_POLL_S,
        progress=report_temperature,
    )
    print(f"Temperature within accepted range: {measured_temperature:.3f} C")
    laser.assert_no_errors()
    if not laser.get_output(TEC_CHANNEL):
        raise ITC5225Error("TEC output switched off while waiting for temperature")

    laser.enable_laser()
    print(f"Laser output is ON. Keeping it on for {on_time_s:g} s...")

    try:
        print(f"Measured LD current: {laser.measure_ld_current():.6f} A")
    except Exception as exc:  # a measurement failure must not prevent shutdown
        print(f"Could not read the measured LD current: {exc}")

    time.sleep(on_time_s)


def main() -> int:
    args = parse_args()

    if args.list:
        resources = list_usb_resources()
        if not resources:
            print("No USB VISA resources found.")
        else:
            for resource in resources:
                print(resource)
        return 0

    if args.read:
        laser = None
        try:
            laser = ITC5225(args.resource)
            read_status(laser)
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        finally:
            if laser is not None:
                laser.close()
        return 0

    if args.off:
        laser = None
        exit_code = 0
        try:
            laser = ITC5225(args.resource)
            switch_off(laser)
            remaining_errors = laser.read_errors()
            if remaining_errors:
                print(
                    f"WARNING: SCPI error(s): {'; '.join(remaining_errors)}",
                    file=sys.stderr,
                )
                exit_code = 1
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            exit_code = 1
        finally:
            if laser is not None:
                laser.close()
        return exit_code

    if args.on_time < 0:
        print("ERROR: --on-time must be >= 0", file=sys.stderr)
        return 2

    laser = None
    exit_code = 0
    try:
        laser = ITC5225(args.resource)
        run(laser, args.on_time)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        exit_code = 1
    finally:
        if laser is not None:
            try:
                try:
                    switch_off(laser)
                except Exception as exc:
                    print(f"WARNING: {exc}", file=sys.stderr)
                    exit_code = 1

                remaining_errors = laser.read_errors()
                if remaining_errors:
                    print(
                        f"WARNING: SCPI error(s): {'; '.join(remaining_errors)}",
                        file=sys.stderr,
                    )
                    exit_code = 1
            except Exception as exc:
                print(f"WARNING: shutdown failed: {exc}", file=sys.stderr)
                exit_code = 1
            finally:
                laser.close()

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
