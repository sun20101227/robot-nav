#include <Arduino.h>
#include <esp_system.h>
#include <protocol.hpp>
#include <safety.hpp>
#include <ultrasonic.hpp>
#include <mecanum.hpp>

#ifndef ROBOT_ENABLE_MOTORS
#define ROBOT_ENABLE_MOTORS 0
#endif
#ifndef ROBOT_ENABLE_LOCAL_RESET
#define ROBOT_ENABLE_LOCAL_RESET 0
#endif
// Validation chassis (plan v7): no remote-start key or wireless e-stop is fitted, so the host may only CLEAR (with the
// e-stop released, everything clear and a fresh zero command); START needs the physical button on the robot.
#ifndef ROBOT_ENABLE_REMOTE_START
#define ROBOT_ENABLE_REMOTE_START 0
#endif
#ifndef ROBOT_ENABLE_REMOTE_CLEAR
#define ROBOT_ENABLE_REMOTE_CLEAR 1
#endif
// Drive: 1 = four-wheel skid-steer (validation chassis, no lateral motion), 0 = four mecanum wheels.
#ifndef ROBOT_DRIVE_SKID
#define ROBOT_DRIVE_SKID 1
#endif
// Effective track for skid-steer (calibrate by spinning on the spot against the IMU); placeholder.
#ifndef ROBOT_TRACK_MM
#define ROBOT_TRACK_MM 450
#endif
// Fitted ultrasonics, bit i = protocol channel i: BLC BL BR BRC (rear) RF RB (right) LB LF (left); all eight fitted.
// The front is covered by the lidar on the Pi; the MCU's own front protection is the bumper switch and the watchdog.
#ifndef ROBOT_INSTALLED_RANGES
#define ROBOT_INSTALLED_RANGES 0xFF
#endif
// Sweep radius about the body centre (chassis 0.50 x 0.40 m, wheels outside: footprint 0.52 x 0.46 m, half
// diagonal about 347 mm -> 350). Design value until
// measured; must equal the Pi's (esp32_bridge envelope_radius_m).
#ifndef ROBOT_ENVELOPE_RADIUS_MM
#define ROBOT_ENVELOPE_RADIUS_MM 350
#endif
// Mecanum lever lx + ly (half wheelbase + half track) and per-wheel speed cap. Placeholders until measured.
#ifndef ROBOT_MECANUM_LEVER_MM
#define ROBOT_MECANUM_LEVER_MM 400
#endif
#ifndef ROBOT_MAX_WHEEL_MM_S
#define ROBOT_MAX_WHEEL_MM_S 200
#endif
// Tilt lock (pitch or roll) in mrad: 175 = 10 degrees. The IMU HAL does not exist yet, so the core
// reports FaultTilt (no valid attitude) and stays locked, which is the intended fail-safe.
#ifndef ROBOT_TILT_LIMIT_MRAD
#define ROBOT_TILT_LIMIT_MRAD 175
#endif
#if ROBOT_ENABLE_MOTORS != 0
#error "No reviewed motor HAL or wiring exists. Motor enable is forbidden."
#endif
#if ROBOT_ENABLE_LOCAL_RESET != 0
#error "Local reset/start GPIO and hardware interlocks are not commissioned."
#endif

namespace {
// Intentionally no pin map, pinMode, digitalWrite, PWM, motor driver or fake
// healthy safety inputs. The independent physical E-stop must remove motor
// power/driver enable electrically; this software cannot replace that circuit.
robot::SafetyConfig makeConfig() {
    robot::SafetyConfig c;
    c.envelope_radius_mm = ROBOT_ENVELOPE_RADIUS_MM;
    c.remote_start_enabled = ROBOT_ENABLE_REMOTE_START != 0;
    c.remote_clear_enabled = ROBOT_ENABLE_REMOTE_CLEAR != 0;
    c.tilt_limit_mrad = ROBOT_TILT_LIMIT_MRAD;
    c.holonomic = ROBOT_DRIVE_SKID == 0;
    c.installed_ranges = ROBOT_INSTALLED_RANGES;
    return c;
}
robot::SafetyCore safety(makeConfig());
robot::StreamParser parser;
robot::DisabledUltrasonicHal ultrasonic_hal;
robot::UltrasonicScheduler ultrasonics(ultrasonic_hal, safety);
uint32_t session = 0;
uint32_t status_sequence = 0;
uint32_t last_status_ms = 0;
const uint32_t kStatusPeriodMs = 50;

void disabledMotorSink(const robot::MotionOutput& output) {
    // Wheel targets are computed so the kinematics path is exercised, but there are no hardware side
    // effects, even if a future coding mistake supplies enable. The PI loop needs the encoder HAL.
    const int16_t vx = output.enabled ? output.vx_mm_s : 0, vy = output.enabled ? output.vy_mm_s : 0;
    const int16_t w = output.enabled ? output.angular_mrad_s : 0;
#if ROBOT_DRIVE_SKID
    (void)vy;  // the safety core already refused any lateral command
    const robot::WheelTargets wheels = robot::skidInverse(vx, w, ROBOT_TRACK_MM, ROBOT_MAX_WHEEL_MM_S);
#else
    const robot::WheelTargets wheels = robot::mecanumInverse(vx, vy, w, ROBOT_MECANUM_LEVER_MM, ROBOT_MAX_WHEEL_MM_S);
#endif
    (void)wheels;
}

void sendStatus(uint32_t now) {
    robot::StatusReport report = safety.statusReport(now);
    // Encoders stay 0 until a reviewed encoder HAL exists.
    uint8_t bytes[robot::kHeaderSize + robot::kStatusPayload + 2];
    const std::size_t size = robot::encodeStatus(report, status_sequence++, session, bytes, sizeof bytes);
    if (size != 0 && Serial.availableForWrite() >= static_cast<int>(size)) Serial.write(bytes, size);
}
}  // namespace

void setup() {
    Serial.begin(115200);
    // The MCU owns the session: a fresh hardware-random ID per boot, announced only through STATUS.
    // A host can never create or choose a session over the serial line.
    do { session = esp_random(); } while (session == 0);
    safety.establishSession(session);
    safety.setInputs(robot::SafetyInputs(), millis());
    disabledMotorSink(robot::MotionOutput());
}

void loop() {
    const uint32_t now = millis();
    safety.tick(now);
    ultrasonics.poll(now);
    // Bounded UART work per iteration prevents a byte flood starving watchdog.
    for (unsigned budget = 0; budget < 64 && Serial.available() > 0; ++budget) {
        const int byte = Serial.read();
        if (byte < 0) break;
        robot::Frame frame;
        const bool decoded = parser.push(static_cast<uint8_t>(byte), frame);
        if (parser.takeFault()) safety.protocolFault();
        if (decoded) safety.receive(frame, millis());
        disabledMotorSink(safety.output(millis()));
    }
    disabledMotorSink(safety.output(millis()));
    if (robot::elapsedMs(millis(), last_status_ms) >= kStatusPeriodMs) {
        last_status_ms = millis();
        sendStatus(last_status_ms);
    }
    // No delay(), pulseIn(), busy waiting, automatic reset, or auto-arm.
}
