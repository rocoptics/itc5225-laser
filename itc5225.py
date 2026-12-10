"""Reusable SCPI control for the Thorlabs ITC5225 laser diode controller.

The LDC (laser diode controller) and TEC (thermoelectric controller) channels
are used here.  The command names follow the ITC5225 SCPI Programmer's
Reference V1.1.116.

Typical use::

    from itc5225 import ITC5225

    with ITC5225("USB0::0x1313::0x8281::M01299293::INSTR") as laser:
        print(laser.idn())
        laser.set_current_limit(0.078)
        laser.set_current_setpoint(0.010)
        laser.enable_laser()
        ...
"""

from __future__ import annotations

import time
from collections.abc import Callable

import pyvisa

LDC_CHANNEL = 1
TEC_CHANNEL = 2
DEFAULT_TIMEOUT_MS = 5000
DEFAULT_CURRENT_TOLERANCE_A = 1e-4  # 0.1 mA
DEFAULT_TEMPERATURE_TOLERANCE_C = 0.1  # 0.1 degC
DEFAULT_TEMPERATURE_WINDOW_C = 0.5  # fallback if the TEC window is unavailable
DEFAULT_TEMPERATURE_TIMEOUT_S = 180.0
DEFAULT_TEMPERATURE_POLL_S = 0.5
DEFAULT_OUTPUT_DELAY_MARGIN_S = 5.0
DEFAULT_OUTPUT_STATE_POLL_S = 0.5


class ITC5225Error(RuntimeError):
    """Raised when the ITC5225 reports an error or a read-back check fails."""


def _as_bool(value: str) -> bool:
    return value.strip().upper() in {"1", "ON", "TRUE"}


def _error_code(response: str) -> int:
    return int(response.split(",", 1)[0].strip().strip('"'))


def list_usb_resources() -> list[str]:
    """Return the VISA resource strings of all USB instruments."""
    rm = pyvisa.ResourceManager()
    try:
        return sorted(r for r in rm.list_resources() if r.startswith("USB"))
    finally:
        rm.close()


def validate_readback(
    name: str,
    expected: float,
    measured: float,
    tolerance: float = DEFAULT_CURRENT_TOLERANCE_A,
) -> None:
    """Raise ITC5225Error if *measured* differs from *expected* by too much."""
    if abs(expected - measured) > tolerance:
        raise ITC5225Error(
            f"{name} was not applied: requested {expected:.6f}, "
            f"read back {measured:.6f} (tolerance {tolerance:.6f})"
        )


class ITC5225:
    """Thin, reusable SCPI wrapper around one ITC5225 LDC channel."""

    def __init__(self, resource: str, timeout_ms: int = DEFAULT_TIMEOUT_MS):
        self.resource = resource
        self._rm = pyvisa.ResourceManager()
        try:
            self._instr = self._rm.open_resource(resource)
            self._instr.timeout = timeout_ms
        except Exception:
            self._rm.close()
            raise

    def __enter__(self) -> "ITC5225":
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()

    # ------------------------------------------------------------------ raw I/O
    def _write(self, command: str) -> None:
        self._instr.write(command)

    def _query(self, command: str) -> str:
        return self._instr.query(command).strip()

    def close(self) -> None:
        instr, rm = getattr(self, "_instr", None), getattr(self, "_rm", None)
        self._instr = None
        self._rm = None
        try:
            if instr is not None:
                instr.close()
        finally:
            if rm is not None:
                rm.close()

    # ------------------------------------------------------------- identification
    def idn(self) -> str:
        return self._query("*IDN?")

    # --------------------------------------------------------------- current limit
    def get_current_limit(self) -> float:
        return float(self._query(f"SOURce{LDC_CHANNEL}:CURRent:LIMit?"))

    def set_current_limit(
        self, amps: float, tolerance: float = DEFAULT_CURRENT_TOLERANCE_A
    ) -> float:
        """Set and read back the LDC current limit in ampere.

        If the current limit already matches within *tolerance*, it is not
        written again.
        """
        measured = self.get_current_limit()
        if abs(measured - amps) <= tolerance:
            return measured

        self._write(f"SOURce{LDC_CHANNEL}:CURRent:LIMit {amps:.6f}")
        measured = self.get_current_limit()
        validate_readback("current limit", amps, measured, tolerance)
        return measured

    # ------------------------------------------------------------ current setpoint
    def get_current_setpoint(self) -> float:
        return float(self._query(f"SOURce{LDC_CHANNEL}:CURRent?"))

    def set_current_setpoint(
        self, amps: float, tolerance: float = DEFAULT_CURRENT_TOLERANCE_A
    ) -> float:
        """Set and read back the LDC constant-current setpoint in ampere.

        If the current setpoint already matches within *tolerance*, it is not
        written again.
        """
        measured = self.get_current_setpoint()
        if abs(measured - amps) <= tolerance:
            return measured

        self._write(f"SOURce{LDC_CHANNEL}:CURRent {amps:.6f}")
        measured = self.get_current_setpoint()
        validate_readback("current setpoint", amps, measured, tolerance)
        return measured

    def measure_ld_current(self) -> float:
        """Return the measured laser diode current in ampere."""
        return float(self._query(f"MEASure{LDC_CHANNEL}:CURRent1?"))

    # ------------------------------------------------------------- temperature (TEC)
    def get_temperature_unit(self) -> str:
        return self._query(f"UNIT{TEC_CHANNEL}:TEMP?").strip().upper()

    def get_temperature_setpoint(self) -> float:
        return float(self._query(f"SOURce{TEC_CHANNEL}:TEMPerature?"))

    def measure_temperature(self) -> float:
        """Return the measured TEC temperature in the user temperature unit."""
        return float(self._query(f"MEASure{TEC_CHANNEL}:TEMPerature?"))

    def get_temperature_protection_window(self) -> float:
        """Return the TEC temperature protection window in the user unit."""
        return float(
            self._query(f"SENSe{TEC_CHANNEL}:TEMPerature:PROTection:WINDow?")
        )

    def wait_for_temperature(
        self,
        target: float,
        tolerance: float | None = None,
        timeout_s: float = DEFAULT_TEMPERATURE_TIMEOUT_S,
        poll_s: float = DEFAULT_TEMPERATURE_POLL_S,
        progress: Callable[[float, float], None] | None = None,
    ) -> float:
        """Wait until the measured TEC temperature is within the accepted range.

        If *tolerance* is None, the TEC temperature protection window is used.
        If that window cannot be read or is not positive, a 0.5 unit fallback
        is used.  *target* and the returned value use the current user
        temperature unit (Celsius in this program).

        Raises ITC5225Error if the target is not reached within *timeout_s*.
        """
        if poll_s <= 0:
            raise ValueError("poll_s must be positive")
        if timeout_s < 0:
            raise ValueError("timeout_s must not be negative")

        if tolerance is None:
            try:
                tolerance = self.get_temperature_protection_window()
            except Exception:
                tolerance = DEFAULT_TEMPERATURE_WINDOW_C
            if tolerance <= 0:
                tolerance = DEFAULT_TEMPERATURE_WINDOW_C
        if tolerance < 0:
            raise ValueError("tolerance must not be negative")

        deadline = time.monotonic() + timeout_s
        measured = self.measure_temperature()
        while True:
            if progress is not None:
                progress(measured, tolerance)
            if abs(measured - target) <= tolerance:
                return measured
            if time.monotonic() >= deadline:
                raise ITC5225Error(
                    f"TEC temperature did not reach {target:.3f} within "
                    f"{tolerance:.3f} after {timeout_s:g} s "
                    f"(last measurement {measured:.3f})"
                )
            time.sleep(poll_s)
            measured = self.measure_temperature()

    def set_temperature(
        self, celsius: float, tolerance: float = DEFAULT_TEMPERATURE_TOLERANCE_C
    ) -> float:
        """Set and read back the TEC temperature setpoint in degrees Celsius.

        The temperature unit is set to Celsius so the value is unambiguous.
        If the setpoint already matches within *tolerance* and the unit is
        already Celsius, neither value is written again.

        The TEC operating mode is not queried or changed by this method;
        verify that the controller is in Constant Temperature mode before
        enabling the TEC output.

        The TEC output state is not changed by this method.
        """
        unit = self.get_temperature_unit()
        if not unit.startswith("C"):
            self._write(f"UNIT{TEC_CHANNEL}:TEMP C")
            unit = self.get_temperature_unit()
            if not unit.startswith("C"):
                raise ITC5225Error(
                    "Could not select Celsius as the temperature unit "
                    f"(read back {unit!r})"
                )

        measured = self.get_temperature_setpoint()
        if abs(measured - celsius) <= tolerance:
            return measured

        self._write(f"SOURce{TEC_CHANNEL}:TEMPerature {celsius:.3f}")
        measured = self.get_temperature_setpoint()
        validate_readback("temperature setpoint", celsius, measured, tolerance)
        return measured

    # -------------------------------------------------------------- operating mode
    def get_operating_mode(self) -> str:
        return self._query(f"SOURce{LDC_CHANNEL}:FUNCtion:MODE?").strip().upper()

    def set_current_mode(self) -> str:
        """Select constant-current mode and verify that it is active."""
        self._write(f"SOURce{LDC_CHANNEL}:FUNCtion:MODE CURR")
        mode = self.get_operating_mode()
        if not mode.startswith("CURR"):
            raise ITC5225Error(f"Could not select constant-current mode (read back {mode!r})")
        return mode

    # --------------------------------------------------------------------- output
    def get_output(self, channel: int = LDC_CHANNEL) -> bool:
        return _as_bool(self._query(f"OUTPut{channel}:STATe?"))

    def get_output_delay(self, channel: int = LDC_CHANNEL) -> float:
        """Return the configured output switch-on delay in seconds."""
        return float(self._query(f"OUTPut{channel}:DELay?"))

    def set_output(self, state: bool, channel: int = LDC_CHANNEL) -> None:
        self._write(f"OUTPut{channel}:STATe {'ON' if state else 'OFF'}")

    def enable_laser(self) -> None:
        """Switch the LDC output on and wait until it reports ON.

        The instrument applies a configured switch-on delay before the output
        becomes active.  Poll the state so the caller can start timing as soon
        as the laser is actually on, rather than always waiting a fixed margin.
        """
        delay_s = self.get_output_delay(LDC_CHANNEL)
        self.set_output(True, LDC_CHANNEL)
        deadline = time.monotonic() + delay_s + DEFAULT_OUTPUT_DELAY_MARGIN_S
        while True:
            if self.get_output(LDC_CHANNEL):
                return
            if time.monotonic() >= deadline:
                raise ITC5225Error("LDC output did not switch on")
            time.sleep(DEFAULT_OUTPUT_STATE_POLL_S)

    def disable_laser(self) -> None:
        """Switch the LDC output off and verify the reported state."""
        if self.get_output(LDC_CHANNEL):
            self.set_output(False, LDC_CHANNEL)

    def enable_tec(self) -> None:
        """Switch the TEC output on if it is not already on."""
        if self.get_output(TEC_CHANNEL):
            return
        self.set_output(True, TEC_CHANNEL)
        if not self.get_output(TEC_CHANNEL):
            raise ITC5225Error("TEC output did not switch on")

    def disable_tec(self) -> None:
        """Switch the TEC output off and verify the reported state."""
        self.set_output(False, TEC_CHANNEL)
        if self.get_output(TEC_CHANNEL):
            raise ITC5225Error("TEC output did not switch off")

    # ---------------------------------------------------------------------- errors
    def read_errors(self) -> list[str]:
        """Drain and return the SCPI error queue."""
        errors = []
        for _ in range(32):
            response = self._query("SYSTem:ERRor?")
            if _error_code(response) == 0:
                break
            errors.append(response)
        return errors

    def assert_no_errors(self) -> None:
        errors = self.read_errors()
        if errors:
            raise ITC5225Error("ITC5225 reported: " + "; ".join(errors))
