"""Unit tests for the pure base-node helpers."""
import math

import pytest

from yachiyo_base.rm_util import (battery_low, battery_stale, calibrate, choose_conn, gyro_z_radps,
                                  limit_envelope, tilt_exceeded, tof_m)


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


def test_gyro_z_applies_sign_scale_and_bias():
    assert gyro_z_radps(90.0) == pytest.approx(math.pi / 2)
    assert gyro_z_radps(90.0, sign=-1.0) == pytest.approx(-math.pi / 2)
    assert gyro_z_radps(90.0, scale=2.0) == pytest.approx(math.pi)
    assert gyro_z_radps(90.0, bias=90.0) == pytest.approx(0.0)
    assert gyro_z_radps(90.0, sign=-1.0, scale=2.0, bias=10.0) == pytest.approx(-math.radians(160.0))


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


def test_battery_stale_fails_closed():
    assert battery_stale(1.0, 30.0) is False
    assert battery_stale(31.0, 30.0) is True


def test_limit_envelope_passes_commands_inside_the_envelope():
    assert limit_envelope(0.08, 0.0, 0.05, 0.10, 0.35) == (0.08, 0.0, 0.05, 1.0)
    # pure rotation at 0.28 rad/s: 0.28 * 0.35 = 0.098 <= 0.10, never scaled
    assert limit_envelope(0.0, 0.0, 0.28, 0.10, 0.35) == (0.0, 0.0, 0.28, 1.0)


def test_limit_envelope_scales_the_coupled_pair():
    # The smoother's per-axis caps allow this: 0.10 + 0.30*0.35 = 0.205, i.e. 2x the real limit.
    vx, vy, wz, scale = limit_envelope(0.10, 0.0, 0.30, 0.10, 0.35)
    assert scale == pytest.approx(0.10 / 0.205)
    assert abs(vx) + abs(vy) + abs(wz) * 0.35 == pytest.approx(0.10)
    assert vx > 0 and wz > 0


def test_limit_envelope_counts_lateral_velocity():
    # The EP can strafe; lateral speed consumes the same envelope budget as forward speed.
    assert limit_envelope(0.05, 0.05, 0.0, 0.10, 0.35) == (0.05, 0.05, 0.0, 1.0)
    vx, vy, wz, scale = limit_envelope(0.08, 0.08, 0.0, 0.10, 0.35)
    assert scale == pytest.approx(0.10 / 0.16)
    assert abs(vx) + abs(vy) + abs(wz) * 0.35 == pytest.approx(0.10)


def test_limit_envelope_rejects_non_finite():
    assert limit_envelope(float("nan"), 0.0, 0.1, 0.10, 0.35) == (0.0, 0.0, 0.0, 0.0)
    assert limit_envelope(0.1, float("inf"), 0.1, 0.10, 0.35) == (0.0, 0.0, 0.0, 0.0)
