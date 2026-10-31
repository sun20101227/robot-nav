"""ToF veto (no ROS, no hardware)."""
import math

import pytest

from yachiyo_base.tof import Veto, parse_layout, to_metres

REAR = "-,rear:-0.16:0:180"


def test_layout_parsing_and_typos_are_errors():
    assert parse_layout("") == []
    slots = parse_layout("front:0.16:0:0,-,rear:-0.16:0:180")
    assert [(s.port, s.name) for s in slots] == [(0, "front"), (2, "rear")]
    assert slots[1].yaw == pytest.approx(math.pi)
    for bad in ("rear:-0.16:0", "rear:a:0:180", "a:0:0:0,a:0:0:0", "x:0:0:0," * 5, "1bad:0:0:0", "r:0:0:nan"):
        with pytest.raises(ValueError):
            parse_layout(bad)


def test_far_obstacle_or_moving_away_is_not_limited():
    v, slots = Veto(), parse_layout(REAR)
    assert v.limit(1.0, slots, [(0.2, 10.0)], 10.0) == (1.0, "")          # forward: away from the rear sensor
    assert v.limit(-0.3, slots, [(5.0, 10.0)], 10.0) == (-0.3, "")        # backing up with 5 m free


def test_approach_speed_is_capped_so_the_car_can_stop():
    v, slots = Veto(), parse_layout(REAR)
    for dist in (0.4, 0.8, 1.5, 3.0):
        allowed, reason = v.limit(-3.5, slots, [(dist, 10.0)], 10.0)
        assert allowed <= 0 and "rear" in reason
        assert v.stop_distance(-allowed) <= dist + 1e-9                    # stops within what it sees
    assert v.limit(-0.5, slots, [(0.2, 10.0)], 10.0)[0] == 0.0            # inside the margin: no approach at all


def test_missing_stale_or_invalid_reading_blocks_only_that_direction():
    v, slots = Veto(), parse_layout(REAR)
    for reading in ((None, 10.0), (2.0, 9.0), (0.0, 10.0), (99.0, 10.0)):  # none, 1 s old, zero, out of range
        allowed, reason = v.limit(-0.2, slots, [reading], 10.0)
        assert allowed == 0.0 and "无有效读数" in reason
        assert v.limit(0.2, slots, [reading], 10.0)[0] == 0.2               # driving away is still allowed


def test_side_sensor_does_not_limit_straight_motion():
    v, slots = Veto(), parse_layout("left:0:0.12:90")
    assert v.limit(1.0, slots, [(0.1, 10.0)], 10.0) == (1.0, "")


def test_to_metres():
    assert to_metres(850) == 0.85
    assert to_metres(0) is None and to_metres("x") is None and to_metres(None) is None
