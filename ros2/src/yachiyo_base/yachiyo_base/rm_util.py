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


def gyro_z_radps(deg_s, sign=1.0, scale=1.0, bias=0.0):
    """EP gyro z -> rad/s. The vendored SDK does not state the unit, so sign/scale/bias are calibrated on the car."""
    return math.radians((float(deg_s) - bias) * scale * sign)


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


def battery_stale(age_s, max_age_s):
    """A missing feed is not the same as a healthy battery: callers must fail closed, not open."""
    return age_s > max_age_s


def tilt_exceeded(pitch_deg, roll_deg, max_deg):
    return max(abs(pitch_deg), abs(roll_deg)) > max_deg


def limit_envelope(vx, vy, wz, max_speed, radius):
    """Coupled limit |vx| + |vy| + |wz|*R <= V.

    Per-axis caps alone allow (0.10, 0, 0.30) = 0.205 m/s of envelope, so whatever runs after the
    smoother must apply this or the car silently executes half of the commanded speed.
    Returns (vx, vy, wz, scale); scale == 1.0 means the command was already inside the envelope.
    Single source of truth: the base node on the car and cmd_vel_unstamp in simulation both call this.
    """
    if not all(math.isfinite(v) for v in (vx, vy, wz)):
        return 0.0, 0.0, 0.0, 0.0
    envelope = abs(vx) + abs(vy) + abs(wz) * radius
    if envelope <= max_speed or envelope <= 0.0:
        return vx, vy, wz, 1.0
    scale = max_speed / envelope
    return vx * scale, vy * scale, wz * scale, scale
