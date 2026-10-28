"""Small pure helpers for the base node (no ROS, no SDK)."""
import math


def tof_m(value_mm, min_m, max_m, stale=False):
    """Convert an EP ToF reading (mm) to metres; anything invalid becomes NaN so it never reads as clear."""
    if stale:
        return math.nan
    d = float(value_mm) / 1000.0
    return d if min_m <= d <= max_m else math.nan


def calibrate(vx, vy, wz, invert_vx=False, invert_wz=False, svx=1.0, svy=1.0, swz=1.0):
    """Apply the EP axis-flip and scale calibration to a published twist."""
    return (vx * svx * (-1.0 if invert_vx else 1.0),
            vy * svy,
            wz * swz * (-1.0 if invert_wz else 1.0))


def choose_conn(has_usb, ap_reachable):
    """Pick a connection for RM_CONN=auto: USB first, then the EP hotspot, then the router."""
    if has_usb:
        return "rndis"
    if ap_reachable:
        return "ap"
    return "sta"


def battery_low(percent, age_s, min_percent, max_age_s=5.0):
    """True only when the reading is fresh and the battery is below the limit."""
    return age_s <= max_age_s and percent >= 0.0 and percent < min_percent


def tilt_exceeded(pitch_deg, roll_deg, max_deg):
    return max(abs(pitch_deg), abs(roll_deg)) > max_deg
