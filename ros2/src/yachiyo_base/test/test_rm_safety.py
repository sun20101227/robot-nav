"""State-machine tests for the Pi-side base interlock (no ROS, no hardware)."""
from yachiyo_base.rm_safety import SafetyState, LOCKED, IDLE, ARMED, RUNNING


def test_power_on_locked_and_clear_needs_the_link():
    s = SafetyState()
    assert s.state == LOCKED
    assert s.clear(False)[0] is False
    assert s.state == LOCKED
    assert s.clear(True)[0] is True
    assert s.state == IDLE


def test_clear_only_from_locked():
    s = SafetyState()
    s.clear(True)
    assert s.clear(True)[0] is False


def test_arm_only_from_idle():
    s = SafetyState()
    assert s.arm(True)[0] is False
    s.clear(True)
    assert s.arm(False)[0] is False
    assert s.arm(True)[0] is True
    assert s.state == ARMED


def test_press_start_only_from_armed():
    s = SafetyState()
    s.clear(True)
    assert s.press_start(True)[0] is False
    s.arm(True)
    assert s.press_start(False)[0] is False
    assert s.press_start(True)[0] is True
    assert s.state == RUNNING


def test_stop_from_any_state_and_no_auto_resume():
    for prep in (lambda s: None, lambda s: s.clear(True), lambda s: (s.clear(True), s.arm(True))):
        s = SafetyState()
        prep(s)
        s.stop("操作员锁停")
        assert s.state == LOCKED
        assert s.clear(True)[0] is True
        assert s.state == IDLE


def test_link_loss_while_running_locks():
    s = SafetyState()
    s.clear(True)
    s.arm(True)
    s.press_start(True)
    assert s.tick(False) is True
    assert s.state == LOCKED
    assert "断开" in s.message


def test_link_loss_locks_from_idle_and_armed_too():
    for prep in (lambda s: s.clear(True), lambda s: (s.clear(True), s.arm(True))):
        s = SafetyState()
        prep(s)
        assert s.tick(False) is True
        assert s.state == LOCKED
        assert s.press_start(True)[0] is False, "reconnected: no blind start from a stale ARMED"
        assert s.arm(True)[0] is False
        assert s.clear(True)[0] is True        # a person clears again


def test_link_loss_while_locked_is_quiet():
    s = SafetyState()
    assert s.tick(False) is False
    assert s.state == LOCKED
