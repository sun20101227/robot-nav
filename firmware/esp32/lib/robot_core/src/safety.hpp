#ifndef ROBOT_SAFETY_HPP
#define ROBOT_SAFETY_HPP

#include "protocol.hpp"

namespace robot {

static const std::size_t kSensorCount = kStatusClearances;  // order as in STATUS
static const uint32_t kControlFreshnessMs = 250;
static const uint32_t kRangeFreshnessMs = 200;

// Unsigned subtraction supports one millis() wrap. Call/update intervals must
// remain below 2^31 ms; timestamps must belong to the same monotonic MCU clock.
inline uint32_t elapsedMs(uint32_t now, uint32_t then) { return now - then; }

struct ClearanceReading {
    bool valid;
    uint16_t clearance_mm;  // Envelope net clearance, NOT raw transducer range.
    uint32_t measured_at_ms;
    ClearanceReading() : valid(false), clearance_mm(0), measured_at_ms(0) {}
};
struct SafetyInputs {
    bool hal_ready;
    bool physical_stop_released;   // whole e-stop chain (on-board buttons and wireless receiver relay)
    bool motor_fault_clear;
    bool remote_start_key;         // on-board key switch "remote start allowed"
    bool estop_receiver_online;    // fail-safe wireless e-stop receiver reports a live link
    uint8_t bumper_mask;           // any set bit = a contact switch is pressed (or its wire is open)
    SafetyInputs() : hal_ready(false), physical_stop_released(false), motor_fault_clear(false),
                     remote_start_key(false), estop_receiver_online(false), bumper_mask(0) {}
};
// Body-centre twist: x forward, y left, omega counter-clockwise.
struct MotionOutput {
    bool enabled;
    int16_t vx_mm_s;
    int16_t vy_mm_s;
    int16_t angular_mrad_s;
    MotionOutput() : enabled(false), vx_mm_s(0), vy_mm_s(0), angular_mrad_s(0) {}
};
// Smallest integer >= sqrt(value) for value <= (2^32-1)^2; bounded loop, no floating point.
uint32_t ceilSqrt(uint64_t value);
// Envelope (outline) speed in um/s: ceil(|(vx, vy)| * 1000) + |omega| * radius. Never under-estimates.
uint32_t envelopeSpeedUmS(int16_t vx_mm_s, int16_t vy_mm_s, int16_t angular_mrad_s, uint16_t radius_mm);
enum Fault : uint32_t {
    FaultBoot = 1u << 0,
    FaultSession = 1u << 1,
    FaultStop = 1u << 2,
    FaultWatchdog = 1u << 3,
    FaultSensor = 1u << 4,
    FaultObstacle = 1u << 5,
    FaultHal = 1u << 6,
    FaultPhysicalStop = 1u << 7,
    FaultMotor = 1u << 8,
    FaultProtocol = 1u << 9,
    FaultMotionLimit = 1u << 10,
    FaultRemoteKey = 1u << 11,
    FaultEstopReceiver = 1u << 12,
    FaultCollision = 1u << 13,
    FaultTilt = 1u << 14
};
// Body attitude from the IMU (gravity-referenced pitch/roll, gyro yaw rate).
struct ImuReading {
    bool valid;
    int16_t pitch_mrad;
    int16_t roll_mrad;
    int16_t yaw_rate_mrad_s;
    uint32_t measured_at_ms;
    ImuReading() : valid(false), pitch_mrad(0), roll_mrad(0), yaw_rate_mrad_s(0), measured_at_ms(0) {}
};
static const uint32_t kImuFreshnessMs = 200;

// Build-time configuration of the safety core (see src/main.cpp for the values used on the robot).
struct SafetyConfig {
    bool local_reset_enabled;   // a local physical button may clear the latch
    uint16_t envelope_radius_mm; // sweep radius for the outline-speed rule; 0 forbids any rotation
    bool remote_start_enabled;  // host CLEAR/START honoured with remote-start key + wireless e-stop receiver
    bool remote_clear_enabled;  // host CLEAR honoured without the key (e-stop released, all clear, fresh zero);
                                // START then still needs the local physical start button
    uint16_t tilt_limit_mrad;   // 0 = no IMU fitted
    bool holonomic;             // false (skid-steer / differential): any lateral velocity is a motion-limit fault
    uint8_t installed_ranges;   // bit i = ultrasonic i fitted; only fitted channels are required and checked
    SafetyConfig() : local_reset_enabled(false), envelope_radius_mm(0), remote_start_enabled(false),
                     remote_clear_enabled(false), tilt_limit_mrad(0), holonomic(true), installed_ranges(0xff) {}
};

// No pins, dynamic allocation, Arduino dependencies, or autonomous recovery.
// Local event methods MUST NOT be wired to network/serial commands.
class SafetyCore {
public:
    // A zero radius forbids turning; nonzero geometry is only for reviewed integrations/tests.
    // remote_start_enabled: CLEAR/START requests from the host are honoured, but only while the
    // remote-start key is on and the wireless e-stop receiver is online and released (protocol v2).
    // tilt_limit_mrad: 0 = no IMU fitted; otherwise the IMU must be valid, fresh (<200 ms) and both pitch
    // and roll within the limit, or the core latches FaultTilt (a top-heavy screen tips over easily).
    explicit SafetyCore(bool local_reset_enabled = false, uint16_t envelope_radius_mm = 0,
                        bool remote_start_enabled = false, uint16_t tilt_limit_mrad = 0);
    explicit SafetyCore(const SafetyConfig& config);
    bool installed(std::size_t index) const { return index < kSensorCount && (installed_ranges_ >> index) & 1u; }
    // Trusted out-of-band simulation hook only. Real session establishment is
    // NOT implemented. The caller must supply a nonzero, fresh boot/connection ID.
    bool establishSession(uint32_t session);
    void disconnect();
    void setInputs(const SafetyInputs& inputs, uint32_t now_ms);
    void updateClearance(std::size_t index, const ClearanceReading& reading, uint32_t now_ms);
    void updateImu(const ImuReading& reading, uint32_t now_ms);
    // Frame must come from decodeFrame/StreamParser (CRC already checked).
    // Structural/range/session/sequence checks are repeated before acceptance.
    bool receive(const Frame& frame, uint32_t now_ms);
    bool localClearFault(uint32_t now_ms);
    bool physicalStart(uint32_t now_ms);
    void physicalStop();
    void protocolFault();
    // Must be called every loop even when there is no UART traffic.
    void tick(uint32_t now_ms);
    // Evaluates tick before returning; no stale nonzero output can be read.
    MotionOutput output(uint32_t now_ms);
    // Snapshot for the STATUS frame (encoders are filled in by the caller's HAL).
    StatusReport statusReport(uint32_t now_ms);

    bool latched() const { return latched_; }
    bool armed() const { return armed_; }
    bool armPending() const { return arm_pending_; }
    uint32_t faults() const { return faults_; }
    bool commandFresh(uint32_t now_ms) const;
    uint32_t session() const { return session_; }
    uint32_t lastSequence() const { return last_sequence_; }
    bool hasSequence() const { return has_sequence_; }
private:
    uint32_t environmentFaults(uint32_t now_ms) const;
    bool freshZero(uint32_t now_ms) const;
    void latch(uint32_t fault);
    void forgetMotion();
    bool remoteConditions() const;
    bool local_reset_enabled_;
    uint16_t envelope_radius_mm_;
    bool remote_start_enabled_;
    bool remote_clear_enabled_;
    bool holonomic_;
    uint8_t installed_ranges_;
    uint16_t tilt_limit_mrad_;
    ImuReading imu_;
    bool latched_;
    bool armed_;
    bool arm_pending_;
    uint32_t faults_;
    uint32_t session_;
    bool has_sequence_;
    uint32_t last_sequence_;
    bool has_motion_;
    uint32_t last_motion_ms_;
    int16_t vx_mm_s_;
    int16_t vy_mm_s_;
    int16_t angular_mrad_s_;
    SafetyInputs inputs_;
    ClearanceReading readings_[kSensorCount];
};
}  // namespace robot
#endif
