"""Regression tests for the scan-rate self-calibration.

Two bugs are covered here:

1. ``calibrate_scan_rate`` measured the sky rate while slewing at
   ``MOSAIC_CHORD_SPEED`` (16x) but then applied ``target / measured_rate``
   directly to the science multiplier. That ignored the measurement speed and
   made the scan ~4.6x too slow (``actual_xy`` ~4.1 instead of ~1). The session
   in ``fixtures/`` is the one that exposed it.

2. The calibration then measured at 16x but applied the result at the science
   speed (~5x). Because the mount's rate per unit is not linear across that
   range, the science rate came out ~20% high (short scans, recon compressed in
   X). The calibration now measures at the science speed and re-measures until
   the residual is small.
"""

import csv
import math
import os

import pytest

from conftest import FIXTURES, SESSION_CFG, load_scan


def _session():
    return load_scan(SESSION_CFG)


class _Clock(object):
    """Deterministic clock; sleep() just advances it."""

    def __init__(self):
        self.t = 1000.0

    def time(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


def _install_harness(ns, clock, on_disk_reads=6, moveaxis_rates=None):
    """Stub time / watcher / limb search so calibrate_scan_rate runs headless.

    The fake watcher advances the mount in step with the clock, so the measured
    RA delta reflects the rate MoveAxis was set to.
    """
    class FakeWatcher(object):
        def __init__(self, camera):
            self.mount = ns["mount"]
            self._last = None
            self._n = 0
            self._latest = None

        @property
        def latest(self):
            now = clock.time()
            if self._last is not None:
                self.mount.advance(now - self._last)
            self._last = now
            self._n += 1
            if self._n <= on_disk_reads:
                self._latest = (1000.0, 50000.0)   # on disk
            else:
                self._latest = (1000.0, 50.0)      # off disk (trailing limb)
            return self._latest

        def start(self):
            pass

        def stop(self):
            pass

        def wait_first(self, timeout=3.0):
            return True

    ns["time"] = clock
    ns["FrameWatcher"] = FakeWatcher
    ns["find_solar_limb"] = lambda max_search=None: True
    if moveaxis_rates is not None:
        real_moveaxis = ns["mount"].MoveAxis

        def recording_moveaxis(axis, rate):
            if axis == 0:
                moveaxis_rates.append(rate)
            real_moveaxis(axis, rate)

        ns["mount"].MoveAxis = recording_moveaxis


def _nonlinear_advance(mount, k0, k1):
    """Mount whose rate per unit is ``k0 + k1*multiplier`` (k1 < 0 = faster slow)."""
    def advance(seconds):
        m = mount._ra_rate
        per_unit = k0 + k1 * abs(m)
        mount.RA = (mount.RA + m * per_unit * seconds / 54000.0) % 24.0
        mount.Dec = mount.Dec + mount._dec_rate * mount.sidereal * seconds / 3600.0

    return advance


def test_factor_normalises_by_measure_speed():
    ns = _session()
    factor_fn = ns["scan_rate_calibration_factor"]
    per_unit = 13.35          # the mount's real arcsec/s per multiplier unit
    measure_speed = ns["scan_multiplier"]   # the calibration measures here
    measured = measure_speed * per_unit
    target = 51.70
    mult = 3.437
    factor = factor_fn(measured, measure_speed, target, mult)
    assert factor == pytest.approx((target / per_unit) / mult, rel=1e-9)
    # Applying the factor makes the sky move exactly at the target rate.
    assert mult * factor * per_unit == pytest.approx(target, rel=1e-9)


def test_factor_none_for_invalid_input():
    ns = _session()
    factor_fn = ns["scan_rate_calibration_factor"]
    assert factor_fn(0.0, 16.0, 51.7, 3.4) is None
    assert factor_fn(200.0, 0.0, 51.7, 3.4) is None
    assert factor_fn(200.0, 16.0, 51.7, 0.0) is None


def test_old_formula_is_off_by_the_measurement_speed():
    """The old ``target/measured`` was ~4.6x too small for real numbers."""
    target, measured, measure_speed, sidereal = 51.70, 213.7, 16.0, 15.04
    mult = target / sidereal
    old = target / measured
    new = (target / (measured / measure_speed)) / mult
    assert old < 0.5                       # would have been rejected by the guard
    assert new > 1.0
    assert new / old == pytest.approx(measure_speed * sidereal / target, rel=0.01)


def test_guard_rejects_the_old_factor():
    ns = _session()
    target = ns["PIXEL_SCALE"] * ns["fps"]
    old_factor = target / 213.7            # the buggy value (~0.24)
    assert not (0.3 <= old_factor <= 3.0)


def test_session_log_shows_the_bug():
    """The fixture log is the one that exposed the bug (actual_xy ~4.1)."""
    path = os.path.join(FIXTURES, "scan_log.csv")
    with open(path) as fh:
        rows = list(csv.DictReader(fh))
    assert rows
    xy = [float(r["actual_xy"]) for r in rows if r["actual_xy"]]
    assert xy and max(xy) > 3.0
    factors = [float(r["calibration_factor"]) for r in rows if r["calibration_factor"]]
    assert factors and min(factors) < 0.5


def test_actual_xy_uses_the_calibrated_rate():
    """actual_xy must reflect the measured rate per unit, not nominal sidereal."""
    ns = _session()
    assert ns["sky_rate_per_unit"]() == ns["SIDEREAL"]
    ns["_calibration"][0] = {"applied": True, "measured_per_unit": 13.35}
    assert ns["sky_rate_per_unit"]() == pytest.approx(13.35)


def test_calibration_measures_at_the_science_speed():
    """The traverse must run at scan_multiplier, never at MOSAIC_CHORD_SPEED."""
    ns = _session()
    m0 = ns["scan_multiplier"]
    rates = []
    _install_harness(ns, _Clock(), moveaxis_rates=rates)
    ns["mount"].sidereal = 13.35
    assert ns["calibrate_scan_rate"]() is not None
    forward = [r for r in rates if r > 0]
    assert forward
    assert forward[0] == pytest.approx(m0, rel=1e-9)
    assert all(r < ns["MOSAIC_CHORD_SPEED"] for r in forward)


def test_calibrate_scan_rate_targets_the_rate():
    """End-to-end: drive calibrate_scan_rate() with a simulated linear mount."""
    ns = _session()
    target = ns["PIXEL_SCALE"] * ns["fps"]
    mount = ns["mount"]
    mount.sidereal = 13.35                 # the mount's real rate per unit
    per_unit = mount.sidereal * math.cos(math.radians(mount.Dec))
    _install_harness(ns, _Clock())

    factor = ns["calibrate_scan_rate"]()
    assert factor is not None
    assert ns["_calibration"][0]["applied"] is True
    # The corrected multiplier must make the sky move at the target rate, and
    # scan_speed (used for the durations) must be that real rate, not nominal.
    sky_rate = ns["scan_multiplier"] * per_unit
    assert sky_rate == pytest.approx(target, rel=0.03)
    assert ns["scan_speed"] == pytest.approx(target, rel=0.03)


def test_calibration_converges_with_a_nonlinear_mount():
    """A mount whose rate per unit changes with speed still lands on target.

    This is the case the science-speed measurement fixes: extrapolating a 16x
    measurement to the science speed would leave a large residual.
    """
    ns = _session()
    mount = ns["mount"]
    k0, k1 = 16.5, -0.4                     # per unit falls as the speed rises
    mount.advance = _nonlinear_advance(mount, k0, k1)
    _install_harness(ns, _Clock())

    target = ns["PIXEL_SCALE"] * ns["fps"]
    assert ns["calibrate_scan_rate"]() is not None
    m = ns["scan_multiplier"]
    sky_rate = m * (k0 + k1 * m) * math.cos(math.radians(mount.Dec))
    assert sky_rate == pytest.approx(target, rel=0.03)
