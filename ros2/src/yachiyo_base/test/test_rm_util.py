"""Unit tests for the pure base-node helpers."""
import math

import pytest

from yachiyo_base.rm_util import battery_low, calibrate, choose_conn, tilt_exceeded, tof_m


def test_tof_valid_and_invalid():
    assert tof_m(1000, 0.02, 4.0) == 1.0
    assert math.isnan(tof_m(0, 0.02, 4.0))
    assert math.isnan(tof_m(5000, 0.02, 4.0))
    assert math.isnan(tof_m(1000, 0.02, 4.0, stale=True))


def test_calibrate_defaults_pass_through():
    assert calibrate(0.1, 0.0, 0.3) == (0.1, 0.0, 0.3)


def test_calibrate_flips_and_scales():
    vx, vy, wz = calibrate(0.1, 0.05, 0.3, invert_vx=True, invert_wz=True, svx=2.0, svy=3.0, swz=0.5)
    assert vx == pytest.approx(-0.2)
    assert vy == pytest.approx(0.15)
    assert wz == pytest.approx(-0.15)


def test_choose_conn_prefers_usb_then_ap_then_sta():
    assert choose_conn(True, True) == "rndis"
    assert choose_conn(False, True) == "ap"
    assert choose_conn(False, False) == "sta"


def test_battery_low_needs_fresh_reading():
    assert battery_low(10, 1.0, 15) is True
    assert battery_low(50, 1.0, 15) is False
    assert battery_low(10, 10.0, 15) is False
    assert battery_low(-1, 0.1, 15) is False


def test_tilt_exceeded():
    assert tilt_exceeded(0, 0, 30) is False
    assert tilt_exceeded(31, 0, 30) is True
    assert tilt_exceeded(0, -45, 30) is True
