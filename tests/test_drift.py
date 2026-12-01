"""Polar-drift bookkeeping: the summary must not count the Dec centring moves.

Regression: the drift summary compared ``mount.Dec`` after each cycle's
alignment, and the Dec centring moves the axis, so those corrections were
counted as drift and dominated the number. The natural (pre-centring) Dec is
now recorded, and the centring's own Dec move is tracked separately as the
Sun's frame-referenced drift.
"""

import pytest

from conftest import SESSION_CFG, load_scan


class _Clock(object):
    def __init__(self):
        self.t = 1000.0

    def time(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


def _prepare(ns):
    ns["find_solar_limb"] = lambda *a, **k: True
    ns["measure_slit_scale"] = lambda: None
    ns["ENABLE_AUTO_EXP"] = False
    ns["time"] = _Clock()
    ns["_limb_dec_natural"][0] = None
    ns["_dec_correction_total"][0] = 0.0


def test_quick_realign_records_natural_dec():
    ns = load_scan(SESSION_CFG)
    _prepare(ns)
    mount = ns["mount"]
    ra = ns["do_quick_realign"]()
    assert ra is not False
    assert ns["_limb_dec_natural"][0] == pytest.approx(mount.Dec)


def test_full_alignment_records_natural_dec_before_centering():
    ns = load_scan(SESSION_CFG)
    _prepare(ns)
    mount = ns["mount"]
    dec0 = mount.Dec

    def fake_center():
        mount.Dec -= 100.0 / 3600.0     # the centring moves the axis
        return True

    ns["center_dec"] = fake_center
    assert ns["do_full_alignment"]() is not False
    # The recorded Dec is the natural one, before the centring moved it.
    assert ns["_limb_dec_natural"][0] == pytest.approx(dec0)
    # The centring move is tracked separately, as the frame-referenced drift.
    assert ns["_dec_correction_total"][0] == pytest.approx(-100.0, abs=0.1)


def test_failed_centering_still_records_natural_dec():
    ns = load_scan(SESSION_CFG)
    _prepare(ns)
    mount = ns["mount"]
    dec0 = mount.Dec
    ns["center_dec"] = lambda: False
    assert ns["do_full_alignment"]() is False
    assert ns["_limb_dec_natural"][0] == pytest.approx(dec0)
