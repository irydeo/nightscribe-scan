"""Dec centring (left/right loop): empirical sign, sensitivity and restore.

Regression for the silent de-centring: the loop used to assume the direction
of the Dec correction, so a camera/Dec-axis/meridian orientation that reversed
the response turned it into positive feedback and walked the Sun out of the
slit while reporting nothing wrong. The new loop learns the direction from a
probe, refuses to chase a blind metric, and restores Dec on failure.
"""

import pytest

from conftest import SESSION_CFG, load_scan


class FakeClock(object):
    """Stands in for the ``time`` module: sleep() advances the mount."""

    def __init__(self, mount):
        self.mount = mount

    def sleep(self, seconds):
        self.mount.advance(seconds)

    def time(self):
        return 0.0


def _install(ns, metric):
    """Wire a synthetic left/right metric and a mount-advancing clock."""
    mount = ns["mount"]
    ns["measure_left_right_means"] = metric
    ns["time"] = FakeClock(mount)
    return mount


def _linear_metric(mount, center_deg, gain_per_deg, invert=False):
    """A metric with offset = gain*(Dec-center), returned as (L, R) means."""
    gain = -gain_per_deg if invert else gain_per_deg

    def metric():
        offset = gain * (mount.Dec - center_deg)
        return (1.0 + offset, 1.0 - offset)

    return metric


def test_center_dec_converges_with_normal_sign():
    ns = load_scan(SESSION_CFG)
    mount = ns["mount"]
    center = mount.Dec
    mount.Dec = center + 0.05          # ~180" off centre
    _install(ns, _linear_metric(mount, center, 2.8))
    assert ns["center_dec"]() is True
    assert abs(mount.Dec - center) < 0.02


def test_center_dec_learns_inverted_sign():
    """The response is reversed: the old fixed sign fed back positively."""
    ns = load_scan(SESSION_CFG)
    mount = ns["mount"]
    center = mount.Dec
    mount.Dec = center + 0.05
    _install(ns, _linear_metric(mount, center, 2.8, invert=True))
    assert ns["center_dec"]() is True
    assert abs(mount.Dec - center) < 0.02


def test_center_dec_insensitive_metric_restores():
    """A metric that does not react to Dec must not be chased."""
    ns = load_scan(SESSION_CFG)
    mount = ns["mount"]
    center = mount.Dec
    mount.Dec = center + 0.05
    _install(ns, lambda: (1.0 - 0.14, 1.0 + 0.14))   # constant offset
    before = mount.Dec
    assert ns["center_dec"]() is False
    # The probe moved Dec, so the routine must have put it back.
    assert abs(mount.Dec - before) < 2.0 / 3600.0


def test_center_dec_static_mount_returns_false():
    """If mount.Dec does not move during the probe, abort cleanly."""
    ns = load_scan(SESSION_CFG)
    mount = ns["mount"]
    _install(ns, lambda: (1.0 - 0.14, 1.0 + 0.14))
    mount.advance = lambda seconds: None   # MoveAxis never moves Dec
    before = mount.Dec
    assert ns["center_dec"]() is False
    assert mount.Dec == before


def test_center_dec_no_convergence_restores():
    """Too far off to fix within the budget: fail and restore Dec."""
    ns = load_scan(SESSION_CFG)
    mount = ns["mount"]
    center = mount.Dec
    mount.Dec = center + 0.3           # ~1080", more than the total budget
    _install(ns, _linear_metric(mount, center, 2.8))
    before = mount.Dec
    assert ns["center_dec"]() is False
    assert abs(mount.Dec - before) < 3.0 / 3600.0


def test_center_dec_detects_divergence():
    """If a correction makes it worse, stop instead of running away."""
    ns = load_scan(SESSION_CFG)
    mount = ns["mount"]
    center = mount.Dec
    mount.Dec = center + 0.05
    _install(ns, _linear_metric(mount, center, 2.8))
    # After the probe nudge, integrate Dec with the opposite sign, as if the
    # axis polarity flipped mid-loop. The correction then increases |offset|.
    state = {"n": 0}
    real_advance = mount.advance

    def flipped(seconds):
        state["n"] += 1
        if state["n"] <= 1:
            real_advance(seconds)
        else:
            mount.Dec -= mount._dec_rate * mount.sidereal * seconds / 3600.0

    mount.advance = flipped
    assert ns["center_dec"]() is False


def test_do_full_alignment_aborts_on_center_failure():
    """A failed centring must stop the alignment, not scan off-centre."""
    ns = load_scan(SESSION_CFG)
    ns["find_solar_limb"] = lambda *a, **k: True
    ns["center_dec"] = lambda: False
    ns["measure_slit_scale"] = lambda: None
    ns["ENABLE_AUTO_EXP"] = False
    ns["time"] = FakeClock(ns["mount"])
    assert ns["do_full_alignment"]() is False
