#!/usr/bin/env python3
"""Interactive control of an ITC5225 laser current and temperature controller.

Sequence:
  1. List the available USB VISA resources and let the user select one.
  2. Set and verify the TEC temperature setpoint at 25 degC, enable the TEC
     output, and wait until the measured temperature is within the TEC
     temperature protection window of the setpoint.
  3. Show the current limit without changing it, then ask for a current
     setpoint that does not exceed that limit and a laser on time.
  4. Show the configuration and ask for confirmation. Answering "N" switches
     the laser off and exits. Answering "Y" applies the current setpoint and
     enables the laser output.
  5. Monitor the measured temperature and current every 2 s for the requested
     on time. Ctrl+C ends the run early. In both cases the laser is switched
     off and the TEC output is left on.

Run ``python3 itc5225_cli.py --list`` to show the USB VISA resources.
Run ``python3 itc5225_cli.py --read`` to list the USB VISA resources, select
one, and print the current settings and measurements without changing any
instrument state.
Run ``python3 itc5225_cli.py --off`` to list the USB VISA resources, select
one, and switch the laser and TEC outputs off.
"""

from __future__ import annotations

import argparse
import math
import sys
import time

from itc5225 import (
    ITC5225,
    ITC5225Error,
    LDC_CHANNEL,
    TEC_CHANNEL,
    list_usb_resources,
)

# Prompt defaults for the interactive configuration.
CURRENT_SETPOINT_A = 0.010
DEFAULT_ON_TIME_S = 10.0
TEMPERATURE_C = 25.0
TEMPERATURE_TIMEOUT_S = 180.0
TEMPERATURE_POLL_S = 0.5
TEMPERATURE_REPORT_INTERVAL_S = 2.0
MONITOR_INTERVAL_S = 2.0


class UserAbort(Exception):
    """Raised when the user cancels an interactive prompt."""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--resource",
        default=None,
        help="VISA resource string; skips the interactive device selection",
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


def switch_laser_off(laser: ITC5225) -> None:
    """Switch only the laser output off, leaving the TEC output untouched."""
    laser.disable_laser()
    print("Laser output is OFF.")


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
    print("TEC mode: <not queried; verify Constant Temperature on the front panel>")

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


def select_resource(resources: list[str]) -> str | None:
    """Ask the user to select one of the listed VISA resources."""
    print("Available VISA devices:")
    for index, resource in enumerate(resources, start=1):
        print(f"  {index}. {resource}")

    while True:
        try:
            answer = input(
                f"Select a device [1-{len(resources)}] (empty to quit): "
            ).strip()
        except EOFError:
            print()
            return None
        except KeyboardInterrupt:
            print()
            raise

        if not answer:
            return None
        try:
            choice = int(answer)
        except ValueError:
            print(f"Please enter a number between 1 and {len(resources)}.")
            continue
        if 1 <= choice <= len(resources):
            return resources[choice - 1]
        print(f"Please enter a number between 1 and {len(resources)}.")


def choose_resource() -> str | None:
    """List USB VISA resources and return the selected one, or None to quit."""
    resources = list_usb_resources()
    if not resources:
        print("No USB VISA resources found.")
        return None
    try:
        resource = select_resource(resources)
    except KeyboardInterrupt:
        print("No device selected.")
        return None
    if resource is None:
        print("No device selected.")
    return resource


def prompt_float(
    label: str,
    default: float | None = None,
    allow_zero: bool = True,
) -> float:
    """Read a finite, non-negative float from the user."""
    suffix = f" [{default:g}]" if default is not None else ""
    while True:
        try:
            answer = input(f"{label}{suffix}: ").strip()
        except EOFError:
            print()
            raise UserAbort("Input closed; nothing was applied.")

        if not answer and default is not None:
            return default
        try:
            value = float(answer)
        except ValueError:
            print("Please enter a number.")
            continue
        if not math.isfinite(value):
            print("Please enter a finite number.")
            continue
        if value < 0 or (not allow_zero and value == 0):
            requirement = "greater than 0" if not allow_zero else "0 or greater"
            print(f"Please enter a value that is {requirement}.")
            continue
        return value


def prompt_current_setpoint(limit_a: float) -> float:
    """Ask for a current setpoint that does not exceed *limit_a*."""
    while True:
        setpoint_a = prompt_float(
            "Current setpoint in ampere",
            default=CURRENT_SETPOINT_A,
        )
        if setpoint_a <= limit_a:
            return setpoint_a
        print(
            f"ERROR: setpoint {setpoint_a:.6f} A exceeds the current limit "
            f"{limit_a:.6f} A."
        )


def confirm(prompt: str) -> bool:
    """Ask a yes/no question; return True for Y and False for N."""
    while True:
        try:
            answer = input(prompt).strip().upper()
        except EOFError:
            print()
            raise UserAbort("Input closed; nothing was applied.")

        if answer in {"Y", "YES"}:
            return True
        if answer in {"N", "NO"}:
            return False
        print("Please answer Y or N.")


def prepare_temperature(laser: ITC5225) -> None:
    """Set the temperature, enable the TEC, and wait for stabilization."""
    # A previous run may have left the laser on: start from a safe state.
    laser.disable_laser()
    stale_errors = laser.read_errors()
    if stale_errors:
        print(f"Discarded stale SCPI error(s): {'; '.join(stale_errors)}")

    mode = laser.set_current_mode()
    print(f"Operating mode verified: {mode}")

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


def show_configuration(
    limit_a: float, setpoint_a: float, on_time_s: float
) -> None:
    print()
    print("Configuration:")
    print(f"  Current limit:     {limit_a:.6f} A (not changed)")
    print(f"  Current setpoint:  {setpoint_a:.6f} A")
    print(f"  Temperature:       {TEMPERATURE_C:.3f} C")
    print(f"  Laser on time:     {on_time_s:g} s")
    print("  Laser mode:        constant current")
    print("  TEC output:        ON")
    print()


def monitor(laser: ITC5225, duration_s: float) -> None:
    """Print measured temperature and current for *duration_s* seconds."""
    print(
        f"Monitoring every {MONITOR_INTERVAL_S:g} s for {duration_s:g} s. "
        "Press Ctrl+C to stop."
    )
    deadline = time.monotonic() + duration_s
    while True:
        measured_temperature = laser.measure_temperature()
        measured_current = laser.measure_ld_current()
        timestamp = time.strftime("%H:%M:%S")
        print(
            f"{timestamp}  Temperature: {measured_temperature:.3f} C  "
            f"Current: {measured_current:.6f} A"
        )
        remaining_s = deadline - time.monotonic()
        if remaining_s <= 0:
            return
        time.sleep(min(MONITOR_INTERVAL_S, remaining_s))


def run(laser: ITC5225) -> None:
    print(f"Used device: {laser.idn()}")

    prepare_temperature(laser)

    limit_a = laser.get_current_limit()
    print(f"Current limit (not changed): {limit_a:.6f} A")
    setpoint_a = prompt_current_setpoint(limit_a)
    on_time_s = prompt_float(
        "Laser on time in seconds",
        default=DEFAULT_ON_TIME_S,
        allow_zero=False,
    )
    show_configuration(limit_a, setpoint_a, on_time_s)

    if not confirm("Confirm these settings and enable the laser? (Y/N): "):
        print("Not confirmed; switching everything off.")
        return

    setpoint = laser.set_current_setpoint(setpoint_a)
    print(f"Current setpoint verified: {setpoint:.6f} A")
    laser.assert_no_errors()

    if not laser.get_output(TEC_CHANNEL):
        raise ITC5225Error("TEC output is off; refusing to enable the laser")

    laser.enable_laser()
    print("Laser output is ON.")

    monitor(laser, on_time_s)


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
        resource = args.resource
        if resource is None:
            resource = choose_resource()
            if resource is None:
                return 0
        laser = None
        try:
            laser = ITC5225(resource)
            read_status(laser)
        except Exception as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
        finally:
            if laser is not None:
                laser.close()
        return 0

    if args.off:
        resource = args.resource
        if resource is None:
            resource = choose_resource()
            if resource is None:
                return 0
        laser = None
        exit_code = 0
        try:
            laser = ITC5225(resource)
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

    resource = args.resource
    if resource is None:
        resource = choose_resource()
        if resource is None:
            return 0

    laser = None
    exit_code = 0
    try:
        laser = ITC5225(resource)
        run(laser)
    except KeyboardInterrupt:
        print("\nCtrl+C received. Shutting down...")
    except UserAbort as exc:
        print(f"\n{exc} Shutting down...")
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        exit_code = 1
    finally:
        if laser is not None:
            try:
                try:
                    switch_laser_off(laser)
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
