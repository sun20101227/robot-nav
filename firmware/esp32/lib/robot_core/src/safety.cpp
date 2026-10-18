#include "safety.hpp"

namespace robot {
namespace {
SafetyConfig positional(bool local_reset_enabled, uint16_t envelope_radius_mm, bool remote_start_enabled,
                        uint16_t tilt_limit_mrad) {
    SafetyConfig c;
    c.local_reset_enabled = local_reset_enabled; c.envelope_radius_mm = envelope_radius_mm;
    c.remote_start_enabled = remote_start_enabled; c.tilt_limit_mrad = tilt_limit_mrad;
    return c;
}
}  // namespace
SafetyCore::SafetyCore(bool local_reset_enabled, uint16_t envelope_radius_mm, bool remote_start_enabled,
                       uint16_t tilt_limit_mrad)
    : SafetyCore(positional(local_reset_enabled, envelope_radius_mm, remote_start_enabled, tilt_limit_mrad)) {}
SafetyCore::SafetyCore(const SafetyConfig& config)
    : local_reset_enabled_(config.local_reset_enabled), envelope_radius_mm_(config.envelope_radius_mm),
      remote_start_enabled_(config.remote_start_enabled), remote_clear_enabled_(config.remote_clear_enabled),
      holonomic_(config.holonomic), installed_ranges_(config.installed_ranges),
      tilt_limit_mrad_(config.tilt_limit_mrad), imu_(), latched_(true), armed_(false),
      arm_pending_(false), faults_(FaultBoot), session_(0), has_sequence_(false),
      last_sequence_(0), has_motion_(false), last_motion_ms_(0), vx_mm_s_(0), vy_mm_s_(0),
      angular_mrad_s_(0), inputs_(), readings_() {}

uint32_t ceilSqrt(uint64_t value) {
    uint64_t low = 0, high = 0xffffffffull;  // invariant: answer in [low, high]
    for (unsigned step = 0; step < 33 && low < high; ++step) {
        const uint64_t mid = low + (high - low) / 2;
        if (mid * mid >= value) high = mid; else low = mid + 1;
    }
    return static_cast<uint32_t>(low);
}
uint32_t envelopeSpeedUmS(int16_t vx, int16_t vy, int16_t angular, uint16_t radius_mm) {
    const int64_t x = vx, y = vy;
    const uint64_t squared_um = static_cast<uint64_t>(x * x + y * y) * 1000000ull;
    const uint32_t omega = static_cast<uint32_t>(angular < 0 ? -static_cast<int32_t>(angular) : angular);
    return ceilSqrt(squared_um) + omega * radius_mm;
}

void SafetyCore::forgetMotion() {
    has_motion_ = false;
    last_motion_ms_ = 0;
    vx_mm_s_ = 0;
    vy_mm_s_ = 0;
    angular_mrad_s_ = 0;
}
void SafetyCore::latch(uint32_t fault) {
    latched_ = true;
    armed_ = false;
    arm_pending_ = false;
    faults_ |= fault;
    // Retain last received timestamp/command solely for explicit fresh-zero
    // reset eligibility. The latch unconditionally prevents output.
}
bool SafetyCore::establishSession(uint32_t session) {
    if (session == 0 || session == session_) {
        latch(FaultSession);
        return false;
    }
    session_ = session;
    has_sequence_ = false;
    last_sequence_ = 0;
    forgetMotion();
    latch(FaultSession);
    return true;
}
void SafetyCore::disconnect() {
    session_ = 0;
    has_sequence_ = false;
    forgetMotion();
    latch(FaultSession);
}
void SafetyCore::setInputs(const SafetyInputs& inputs, uint32_t now_ms) {
    inputs_ = inputs;
    tick(now_ms);
}
void SafetyCore::updateClearance(std::size_t index, const ClearanceReading& reading, uint32_t now_ms) {
    tick(now_ms);
    // A reading for a channel that is not fitted means wiring or configuration is wrong: stop.
    if (!installed(index)) {
        latch(FaultSensor);
        return;
    }
    readings_[index] = reading;
    if (elapsedMs(now_ms, reading.measured_at_ms) >= kRangeFreshnessMs)
        readings_[index].valid = false;
    if (!readings_[index].valid)
        latch(FaultSensor);
    else if (reading.clearance_mm <= 500) latch(FaultObstacle);
}
void SafetyCore::updateImu(const ImuReading& reading, uint32_t now_ms) {
    imu_ = reading;
    if (elapsedMs(now_ms, reading.measured_at_ms) >= kImuFreshnessMs) imu_.valid = false;
    tick(now_ms);
}
uint32_t SafetyCore::environmentFaults(uint32_t now_ms) const {
    uint32_t faults = 0;
    if (tilt_limit_mrad_ != 0) {
        const int32_t pitch = imu_.pitch_mrad, roll = imu_.roll_mrad, limit = tilt_limit_mrad_;
        if (!imu_.valid || elapsedMs(now_ms, imu_.measured_at_ms) >= kImuFreshnessMs ||
            pitch > limit || pitch < -limit || roll > limit || roll < -limit) faults |= FaultTilt;
    }
    if (!inputs_.hal_ready) faults |= FaultHal;
    if (!inputs_.physical_stop_released) faults |= FaultPhysicalStop;
    if (!inputs_.motor_fault_clear) faults |= FaultMotor;
    if (inputs_.bumper_mask != 0) faults |= FaultCollision;
    if (remote_start_enabled_) {
        // Remote operation relies on both: losing either locks, and neither is a reason to resume.
        if (!inputs_.remote_start_key) faults |= FaultRemoteKey;
        if (!inputs_.estop_receiver_online) faults |= FaultEstopReceiver;
    }
    for (std::size_t i = 0; i < kSensorCount; ++i) {
        if (!installed(i)) continue;
        const ClearanceReading& r = readings_[i];
        if (!r.valid || elapsedMs(now_ms, r.measured_at_ms) >= kRangeFreshnessMs)
            faults |= FaultSensor;
        else if (r.clearance_mm <= 500)
            faults |= FaultObstacle;
    }
    return faults;
}
bool SafetyCore::commandFresh(uint32_t now_ms) const {
    return has_motion_ && elapsedMs(now_ms, last_motion_ms_) < kControlFreshnessMs;
}
bool SafetyCore::freshZero(uint32_t now_ms) const {
    return commandFresh(now_ms) && vx_mm_s_ == 0 && vy_mm_s_ == 0 && angular_mrad_s_ == 0;
}
void SafetyCore::tick(uint32_t now_ms) {
    // Observed expiry must survive a later full clock wrap.
    if (has_motion_ && !commandFresh(now_ms)) forgetMotion();
    for (std::size_t i = 0; i < kSensorCount; ++i) {
        if (elapsedMs(now_ms, readings_[i].measured_at_ms) >= kRangeFreshnessMs)
            readings_[i].valid = false;
    }
    const uint32_t environment = environmentFaults(now_ms);
    if (environment != 0) latch(environment);
    if ((armed_ || !latched_) && !commandFresh(now_ms)) latch(FaultWatchdog);
}
bool SafetyCore::receive(const Frame& frame, uint32_t now_ms) {
    // Check deadline before processing the arriving packet: a packet at exactly
    // 250 ms cannot hide a missed watchdog deadline or re-arm after that fault.
    tick(now_ms);
    if (!validCommandFrame(frame)) {
        protocolFault();
        return false;
    }
    // A verified STOP may only remove authority: stop even if replayed or from
    // another nonzero session, but do not accept its sequence or freshness.
    if (frame.type == MessageType::Stop) latch(FaultStop);
    if (session_ == 0 || frame.session != session_) {
        latch(FaultSession);
        return false;
    }
    if (has_sequence_ && frame.sequence <= last_sequence_) {
        protocolFault();
        return false;
    }
    if (frame.type == MessageType::Velocity && envelope_radius_mm_ == 0 &&
        readI16LE(frame.payload + 4) != 0) {
        latch(FaultMotionLimit);
        return false;
    }
    if (frame.type == MessageType::Velocity && !holonomic_ && readI16LE(frame.payload + 2) != 0) {
        latch(FaultMotionLimit);  // a skid-steer base cannot move sideways
        return false;
    }
    has_sequence_ = true;
    last_sequence_ = frame.sequence;
    switch (frame.type) {
    case MessageType::Stop:
        latch(FaultStop);
        return true;  // Neither changes nor extends the motion timestamp.
    case MessageType::ArmRequest:
        if (!latched_) arm_pending_ = true;
        return true;  // Request is never an enable; never refreshes watchdog.
    case MessageType::ClearRequest:
        // Same preconditions as the local clear, plus either the remote-start hardware conditions or, with
        // remote clear only, a released e-stop chain. Clearing never moves the robot: it stays disarmed.
        if (latched_ && ((remote_start_enabled_ && remoteConditions()) ||
                         (remote_clear_enabled_ && session_ != 0 && inputs_.physical_stop_released)) &&
            environmentFaults(now_ms) == 0 && freshZero(now_ms)) {
            latched_ = false;
            faults_ = 0;
            armed_ = false;
            arm_pending_ = false;
        }
        return true;  // Never refreshes the watchdog.
    case MessageType::StartRequest:
        if (remote_start_enabled_ && !latched_ && !armed_ && arm_pending_ && remoteConditions() &&
            environmentFaults(now_ms) == 0 && freshZero(now_ms)) {
            armed_ = true;
            arm_pending_ = false;
        }
        return true;
    case MessageType::Velocity:
        has_motion_ = true;
        last_motion_ms_ = now_ms;
        vx_mm_s_ = readI16LE(frame.payload);
        vy_mm_s_ = readI16LE(frame.payload + 2);
        angular_mrad_s_ = readI16LE(frame.payload + 4);
        return true;
    default:
        return false;
    }
}
bool SafetyCore::localClearFault(uint32_t now_ms) {
    tick(now_ms);
    if (!local_reset_enabled_ || !latched_ || session_ == 0 ||
        environmentFaults(now_ms) != 0 || !freshZero(now_ms)) return false;
    latched_ = false;
    faults_ = 0;
    armed_ = false;
    arm_pending_ = false;  // Clear must precede a NEW ARM_REQUEST.
    return true;
}
bool SafetyCore::physicalStart(uint32_t now_ms) {
    tick(now_ms);
    if (latched_ || armed_ || !arm_pending_ || session_ == 0 ||
        environmentFaults(now_ms) != 0 || !freshZero(now_ms)) return false;
    armed_ = true;
    arm_pending_ = false;
    return true;
}
void SafetyCore::physicalStop() { latch(FaultPhysicalStop); }
bool SafetyCore::remoteConditions() const {
    return session_ != 0 && inputs_.remote_start_key && inputs_.estop_receiver_online &&
           inputs_.physical_stop_released;
}
StatusReport SafetyCore::statusReport(uint32_t now_ms) {
    tick(now_ms);
    StatusReport r;
    r.state = latched_ ? StatusLocked : armed_ ? StatusRunning : arm_pending_ ? StatusArmed : StatusIdle;
    if (inputs_.remote_start_key) r.flags |= FlagRemoteStartKey;
    if (inputs_.estop_receiver_online) r.flags |= FlagEstopReceiverOnline;
    if (inputs_.physical_stop_released) r.flags |= FlagEstopReleased;
    if (!inputs_.motor_fault_clear) r.flags |= FlagDriveFault;
    if (inputs_.hal_ready) r.flags |= FlagHalReady;
    r.bumper_mask = inputs_.bumper_mask;
    if (imu_.valid && elapsedMs(now_ms, imu_.measured_at_ms) < kImuFreshnessMs) {
        r.flags |= FlagImuValid;
        r.pitch_mrad = imu_.pitch_mrad; r.roll_mrad = imu_.roll_mrad; r.yaw_rate_mrad_s = imu_.yaw_rate_mrad_s;
    }
    r.faults = static_cast<uint16_t>(faults_ & 0xffffu);
    for (std::size_t i = 0; i < kSensorCount; ++i) {
        if (!installed(i)) continue;
        r.clearance_mm[i] = readings_[i].clearance_mm;
        if (readings_[i].valid && elapsedMs(now_ms, readings_[i].measured_at_ms) < kRangeFreshnessMs)
            r.valid_mask = static_cast<uint8_t>(r.valid_mask | (1u << i));
    }
    r.mcu_ms = now_ms;
    return r;
}
void SafetyCore::protocolFault() { latch(FaultProtocol); }
MotionOutput SafetyCore::output(uint32_t now_ms) {
    tick(now_ms);
    MotionOutput result;
    if (latched_ || !armed_ || !commandFresh(now_ms)) return result;
    result.enabled = true;
    result.vx_mm_s = vx_mm_s_;
    result.vy_mm_s = vy_mm_s_;
    result.angular_mrad_s = angular_mrad_s_;
    uint32_t limit_mm_s = 100;
    for (std::size_t i = 0; i < kSensorCount; ++i) {
        if (installed(i) && readings_[i].clearance_mm <= 800) limit_mm_s = 80;
    }
    // Scale all three components by one factor (direction preserved). Truncation toward zero keeps
    // the result inside the limit: ceil(t) <= N  <=>  t <= N for the integer limit N.
    const uint32_t envelope = envelopeSpeedUmS(vx_mm_s_, vy_mm_s_, angular_mrad_s_, envelope_radius_mm_);
    const int64_t limit = static_cast<int64_t>(limit_mm_s) * 1000;
    if (envelope > limit) {
        result.vx_mm_s = static_cast<int16_t>(vx_mm_s_ * limit / envelope);
        result.vy_mm_s = static_cast<int16_t>(vy_mm_s_ * limit / envelope);
        result.angular_mrad_s = static_cast<int16_t>(angular_mrad_s_ * limit / envelope);
    }
    return result;
}
}  // namespace robot
