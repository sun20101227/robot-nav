#include "protocol.hpp"
#include "safety.hpp"
#include "ultrasonic.hpp"
#include "mecanum.hpp"

#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <cmath>
#include <cstdlib>
#include <limits>

using namespace robot;
namespace {
const uint32_t kSession = 0x11223344u;
unsigned tests = 0;

Frame command(MessageType type, uint32_t sequence, int16_t v = 0, int16_t w = 0,
              uint32_t session = kSession) {
    Frame f;
    f.type = type; f.sequence = sequence; f.session = session;
    if (type == MessageType::Velocity) {
        f.payload_length = kVelocityPayload;
        writeI16LE(f.payload, v); writeI16LE(f.payload + 2, 0); writeI16LE(f.payload + 4, w);
    }
    return f;
}
Frame holo(uint32_t sequence, int16_t vx, int16_t vy, int16_t w, uint32_t session = kSession) {
    Frame f = command(MessageType::Velocity, sequence, vx, w, session);
    writeI16LE(f.payload + 2, vy);
    return f;
}
void ranges(SafetyCore& c, uint32_t now, uint16_t clearance = 1200) {
    for (std::size_t i = 0; i < kSensorCount; ++i) {
        ClearanceReading r;
        r.valid = true; r.clearance_mm = clearance; r.measured_at_ms = now;
        c.updateClearance(i, r, now);
    }
}
void ready(SafetyCore& c, uint32_t now) {
    ranges(c, now);
    SafetyInputs inputs;
    // Synthetic safe inputs are ONLY in native tests, never production HAL.
    inputs.hal_ready = true; inputs.physical_stop_released = true; inputs.motor_fault_clear = true;
    c.setInputs(inputs, now);
    assert(c.establishSession(kSession));
}
void arm(SafetyCore& c, uint32_t now) {
    ready(c, now);
    assert(c.receive(command(MessageType::Velocity, 1), now));
    assert(c.localClearFault(now));
    assert(c.receive(command(MessageType::ArmRequest, 2), now));
    assert(!c.armed());
    assert(c.physicalStart(now));
    assert(c.armed());
    assert(c.output(now).vx_mm_s == 0);
}
void stationary(SafetyCore& c, uint32_t now) {
    const MotionOutput out = c.output(now);
    assert(!out.enabled && out.vx_mm_s == 0 && out.vy_mm_s == 0 && out.angular_mrad_s == 0);
}
void rawCrc(uint8_t* bytes, std::size_t size) {
    const uint16_t crc = crc16CcittFalse(bytes + 2, size - 4);
    bytes[size - 2] = static_cast<uint8_t>(crc);
    bytes[size - 1] = static_cast<uint8_t>(crc >> 8);
}

void testGoldenAndCodec() {
    ++tests;
    const uint8_t check[] = {'1','2','3','4','5','6','7','8','9'};
    assert(crc16CcittFalse(check, sizeof check) == 0x29b1);
    const uint8_t golden[] = {
0xa5,0x5a,0x02,0x03,0x06,0x00,0x04,0x03,0x02,0x01,0x44,0x33,0x22,0x11,0x96,0x00,0x6a,0xff,0xd4,0xfe,0x06,0xbf
    };
    uint8_t bytes[kMaxFrameSize] = {};
    const Frame source = holo(0x01020304u, 150, -150, -300);
    const std::size_t size = encodeFrame(source, bytes, sizeof bytes);
    assert(size == sizeof golden && std::memcmp(bytes, golden, size) == 0);
    Frame decoded;
    assert(decodeFrame(golden, sizeof golden, decoded));
    assert(decoded.sequence == source.sequence && decoded.session == kSession);
    assert(readI16LE(decoded.payload) == 150 && readI16LE(decoded.payload + 2) == -150 &&
           readI16LE(decoded.payload + 4) == -300);
    assert(encodeFrame(source, bytes, size - 1) == 0);
    assert(!decodeFrame(golden, size - 1, decoded));
    assert(!decodeFrame(0, size, decoded));
    bytes[14] ^= 1;
    assert(!decodeFrame(bytes, size, decoded));
    std::memcpy(bytes, golden, size); bytes[14] = 151; rawCrc(bytes, size);
    assert(!decodeFrame(bytes, size, decoded));
    std::memcpy(bytes, golden, size); bytes[2] = 1; rawCrc(bytes, size);  // v1 two-wheel frames rejected
    assert(!decodeFrame(bytes, size, decoded));
    std::memcpy(bytes, golden, size); bytes[16] = 151; bytes[17] = 0; rawCrc(bytes, size);  // vy out of range
    assert(!decodeFrame(bytes, size, decoded));
    std::memcpy(bytes, golden, size); bytes[10] = bytes[11] = bytes[12] = bytes[13] = 0;
    rawCrc(bytes, size); assert(!decodeFrame(bytes, size, decoded));
    assert(encodeFrame(command(MessageType::Status, 1), bytes, sizeof bytes) == 0);
    assert(encodeFrame(command(MessageType::Velocity, 1, -151), bytes, sizeof bytes) == 0);
    assert(encodeFrame(holo(1, -150, 150, 300), bytes, sizeof bytes) == size);  // reverse + lateral valid
    assert(encodeFrame(holo(1, 0, -151, 0), bytes, sizeof bytes) == 0);
    Frame v1 = command(MessageType::Velocity, 1); v1.payload_length = 4;
    assert(encodeFrame(v1, bytes, sizeof bytes) == 0);
    assert(encodeFrame(command(MessageType::Velocity, 1, 150, 301), bytes, sizeof bytes) == 0);
    assert(encodeFrame(command(MessageType::Velocity, 1, 150, -301), bytes, sizeof bytes) == 0);
    const uint8_t stop_golden[] = {
        0xa5,0x5a,0x02,0x01,0x00,0x00,0x01,0x00,0x00,0x00,0x44,0x33,0x22,0x11,0x85,0x47
    };
    const uint8_t arm_golden[] = {
        0xa5,0x5a,0x02,0x02,0x00,0x00,0x02,0x00,0x00,0x00,0x44,0x33,0x22,0x11,0x0a,0xf7
    };
    assert(encodeFrame(command(MessageType::Stop, 1), bytes, sizeof bytes) == sizeof stop_golden);
    assert(std::memcmp(bytes, stop_golden, sizeof stop_golden) == 0);
    assert(decodeFrame(stop_golden, sizeof stop_golden, decoded));
    assert(encodeFrame(command(MessageType::ArmRequest, 2), bytes, sizeof bytes) == sizeof arm_golden);
    assert(std::memcmp(bytes, arm_golden, sizeof arm_golden) == 0);
    assert(decodeFrame(arm_golden, sizeof arm_golden, decoded));
    std::printf("GOLDEN HEX:");
    for (std::size_t i = 0; i < sizeof golden; ++i) std::printf(" %02X", golden[i]);
    std::printf("\n");
}

void testParser() {
    ++tests;
    uint8_t bytes[kMaxFrameSize] = {};
    const std::size_t size = encodeFrame(command(MessageType::Velocity, 4, 100), bytes, sizeof bytes);
    Frame decoded;
    for (std::size_t split = 0; split <= size; ++split) {
        StreamParser parser;
        unsigned accepted = 0;
        for (std::size_t i = 0; i < split; ++i) if (parser.push(bytes[i], decoded)) ++accepted;
        for (std::size_t i = split; i < size; ++i) if (parser.push(bytes[i], decoded)) ++accepted;
        assert(accepted == 1 && decoded.sequence == 4 && parser.bufferedBytes() == 0);
    }
    StreamParser parser;
    unsigned accepted = 0;
    for (unsigned copy = 0; copy < 3; ++copy)
        for (std::size_t i = 0; i < size; ++i) if (parser.push(bytes[i], decoded)) ++accepted;
    assert(accepted == 3);
    const uint8_t overlong[] = {0,0xa5,0xa5,0x5a,2,3,0xff,0xff,0x11,0xa5,0x00};
    for (std::size_t i = 0; i < sizeof overlong; ++i) assert(!parser.push(overlong[i], decoded));
    for (std::size_t i = 0; i < size; ++i) if (parser.push(bytes[i], decoded)) ++accepted;
    assert(accepted == 4);
    uint8_t corrupt[kMaxFrameSize] = {};
    std::memcpy(corrupt, bytes, size); corrupt[size - 1] ^= 0x80;
    for (std::size_t i = 0; i < size; ++i) assert(!parser.push(corrupt[i], decoded));
    for (std::size_t i = 0; i < size; ++i) if (parser.push(bytes[i], decoded)) ++accepted;
    assert(accepted == 5);
    // Plausible but truncated header, immediately followed by a valid frame.
    const uint8_t truncated[] = {0xa5,0x5a,2,3,6,0,0,0};
    for (std::size_t i = 0; i < sizeof truncated; ++i) assert(!parser.push(truncated[i], decoded));
    for (std::size_t i = 0; i < size; ++i) if (parser.push(bytes[i], decoded)) ++accepted;
    assert(accepted == 6);
    uint32_t random = 7;
    for (unsigned i = 0; i < 10000; ++i) {
        random = random * 1664525u + 1013904223u;
        parser.push(static_cast<uint8_t>(random >> 24), decoded);
        assert(parser.bufferedBytes() <= kMaxFrameSize);
    }
    parser.reset(); assert(parser.bufferedBytes() == 0);
    for (std::size_t i = 0; i < size; ++i) if (parser.push(bytes[i], decoded)) ++accepted;
    assert(accepted == 7);
}

void testBootAndLocalEvents() {
    ++tests;
    SafetyCore disabled;
    ready(disabled, 0);
    assert(disabled.latched() && !disabled.armed());
    assert(disabled.receive(command(MessageType::Velocity, 1), 0));
    assert(!disabled.localClearFault(0));  // Reset disabled by default.
    assert(disabled.receive(command(MessageType::ArmRequest, 2), 0));
    assert(!disabled.physicalStart(0)); stationary(disabled, 0);

    SafetyCore c(true, 350);
    ready(c, 0);
    assert(c.receive(command(MessageType::ArmRequest, 1), 0));
    assert(c.receive(command(MessageType::Velocity, 2), 0));
    assert(c.localClearFault(0));
    assert(!c.physicalStart(0));  // Pre-clear ARM was not retained.
    assert(c.receive(command(MessageType::ArmRequest, 3), 0));
    assert(c.receive(command(MessageType::Velocity, 4, 0, 1), 0));
    assert(!c.physicalStart(0));
    assert(c.receive(command(MessageType::Velocity, 5, 1), 0));
    assert(!c.physicalStart(0));
    assert(c.receive(command(MessageType::Velocity, 6), 0));
    assert(c.physicalStart(0));
    assert(!c.physicalStart(0));
    assert(c.output(0).enabled && c.output(0).vx_mm_s == 0);
    SafetyCore rebooted(true);
    stationary(rebooted, 0);
    assert(rebooted.latched() && !rebooted.armed() && rebooted.session() == 0);
}

void testWatchdogBoundary() {
    ++tests;
    SafetyCore c(true); arm(c, 0);
    assert(c.receive(command(MessageType::Velocity, 3, 150), 0));
    ranges(c, 150);
    ranges(c, 249);
    assert(c.output(249).vx_mm_s == 100);
    assert(c.receive(command(MessageType::ArmRequest, 4), 249));
    assert(c.commandFresh(249));
    stationary(c, 250);
    assert((c.faults() & FaultWatchdog) != 0 && !c.commandFresh(250));
    assert(c.receive(command(MessageType::Velocity, 5, 100), 251));
    stationary(c, 251);  // New traffic cannot clear fault.

    SafetyCore arrival(true); arm(arrival, 1000);
    ranges(arrival, 1150);
    ranges(arrival, 1249);
    assert(arrival.receive(command(MessageType::Velocity, 3), 1250));
    assert(arrival.latched()); stationary(arrival, 1250);
}

void testInvalidFreshnessAndSequences() {
    ++tests;
    SafetyCore c(true); arm(c, 0);
    assert(c.receive(command(MessageType::Velocity, 3, 100), 0));
    ranges(c, 150);
    ranges(c, 240);
    assert(c.output(240).enabled && c.faults() == 0);
    assert(!c.receive(command(MessageType::Velocity, 3, 100), 240));
    assert(!c.receive(command(MessageType::Velocity, 4, 100, 0, kSession + 1), 240));
    assert(!c.receive(command(MessageType::Velocity, 4, -151), 240));
    assert(!c.receive(holo(4, 0, 151, 0), 240));
    assert(!c.receive(command(MessageType::Velocity, 4, 151), 240));
    assert(!c.receive(command(MessageType::Velocity, 4, 0, -301), 240));
    Frame invalid = command(MessageType::Velocity, 4); invalid.payload_length = 0;
    assert(!c.receive(invalid, 240));
    invalid = command(MessageType::Velocity, 4); invalid.version = 1;
    assert(!c.receive(invalid, 240));
    assert(!c.receive(command(MessageType::Status, 4), 240));
    assert(!c.receive(command(MessageType::Velocity, 4, 0, 0, 0), 240));
    assert(c.lastSequence() == 3 && c.commandFresh(249));
    stationary(c, 250);

    SafetyCore exhausted(true); ready(exhausted, 0);
    assert(exhausted.receive(command(MessageType::Velocity, 0), 0));
    assert(exhausted.receive(command(MessageType::Velocity, std::numeric_limits<uint32_t>::max()), 1));
    assert(!exhausted.receive(command(MessageType::Velocity, 0), 2));
    assert(!exhausted.receive(command(MessageType::Velocity, std::numeric_limits<uint32_t>::max()), 2));
    assert(!exhausted.establishSession(0));
    assert(!exhausted.establishSession(kSession));
    assert(exhausted.establishSession(kSession + 1));
    assert(!exhausted.commandFresh(2));
    assert(exhausted.receive(command(MessageType::Velocity, 0, 0, 0, kSession + 1), 2));
    assert(exhausted.latched() && !exhausted.armed());
}

void testBadCrcDoesNotRefresh() {
    ++tests;
    SafetyCore c(true); arm(c, 0);
    uint8_t bytes[kMaxFrameSize];
    const std::size_t size = encodeFrame(command(MessageType::Velocity, 3), bytes, sizeof bytes);
    bytes[size - 1] ^= 1;
    StreamParser parser; Frame decoded;
    ranges(c, 150);
    ranges(c, 249);
    for (std::size_t i = 0; i < size; ++i) {
        if (parser.push(bytes[i], decoded)) c.receive(decoded, 249);
    }
    assert(c.lastSequence() == 2);
    stationary(c, 250);
}

void testStopAndRecovery() {
    ++tests;
    SafetyCore c(true); arm(c, 0);
    assert(c.receive(command(MessageType::Velocity, 3, 150), 1));
    assert(c.receive(command(MessageType::Stop, 4), 100));
    stationary(c, 100);
    ranges(c, 250);
    assert(c.commandFresh(250));
    assert(!c.commandFresh(251));  // STOP did not refresh timestamp at 100.
    assert(c.receive(command(MessageType::Velocity, 5, 100), 251));
    assert(!c.localClearFault(251));
    assert(c.receive(command(MessageType::Velocity, 6), 252));
    assert(c.localClearFault(252));
    stationary(c, 252);  // Clear alone is disarmed.
    assert(!c.physicalStart(252));
    assert(c.receive(command(MessageType::ArmRequest, 7), 252));
    assert(c.physicalStart(252));
    assert(c.output(252).vx_mm_s == 0);
    assert(c.receive(command(MessageType::Velocity, 8, 100), 253));
    assert(c.output(253).vx_mm_s == 100);
    assert(!c.receive(command(MessageType::Stop, 1, 0, 0, kSession + 1), 254));
    stationary(c, 254);  // Verified wrong-session STOP is fail-safe only.
    assert(c.lastSequence() == 8);
    assert(!c.receive(command(MessageType::Stop, 8), 255));
    assert(c.lastSequence() == 8);
    c.disconnect();
    assert(c.latched() && c.session() == 0 && !c.commandFresh(255));
}

void testClearanceBoundariesAndFaults() {
    ++tests;
    SafetyCore c(true); arm(c, 0);
    assert(c.receive(command(MessageType::Velocity, 3, 150), 0));
    ranges(c, 0, 801); assert(c.output(0).vx_mm_s == 100);
    ranges(c, 0, 800); assert(c.output(0).vx_mm_s == 80);
    ranges(c, 0, 501); assert(c.output(0).vx_mm_s == 80);
    ranges(c, 0, 500); stationary(c, 0); assert(c.faults() & FaultObstacle);
    ranges(c, 1, 1500); stationary(c, 1); // Obstacle recovery never auto-starts.
    assert(c.receive(command(MessageType::Velocity, 4), 1));
    assert(c.localClearFault(1)); stationary(c, 1);

    SafetyCore missing(true); arm(missing, 0);
    ClearanceReading invalid; missing.updateClearance(4, invalid, 1);
    stationary(missing, 1); assert(missing.faults() & FaultSensor);
    ranges(missing, 1); stationary(missing, 1);
    SafetyCore stale(true); arm(stale, 0);
    assert(stale.output(199).enabled);
    stationary(stale, 200); assert(stale.faults() & FaultSensor);
    SafetyCore one_stale(true); arm(one_stale, 0);
    ranges(one_stale, 200);
    ClearanceReading old;
    old.valid = true; old.clearance_mm = 1200; old.measured_at_ms = 0;
    one_stale.updateClearance(2, old, 200);
    stationary(one_stale, 200); assert(one_stale.faults() & FaultSensor);
    SafetyCore turning(true, 300); arm(turning, 0);
    assert(turning.receive(command(MessageType::Velocity, 3, 0, 300), 0));
    assert(turning.output(0).angular_mrad_s == 300);
    ranges(turning, 0, 500); stationary(turning, 0); // Pure rotation also blocked.
    SafetyCore no_hal(true);
    ranges(no_hal, 0);
    assert(no_hal.establishSession(kSession));
    assert(no_hal.receive(command(MessageType::Velocity, 1), 0));
    assert(!no_hal.localClearFault(0)); stationary(no_hal, 0);
    SafetyCore interlock(true); arm(interlock, 0);
    interlock.setInputs(SafetyInputs(), 1); stationary(interlock, 1);
    assert((interlock.faults() & (FaultHal | FaultMotor | FaultPhysicalStop)) ==
           (FaultHal | FaultMotor | FaultPhysicalStop));
    SafetyCore localstop(true); arm(localstop, 0); localstop.physicalStop(); stationary(localstop, 0);
}

void testTimeWrap() {
    ++tests;
    const uint32_t start = std::numeric_limits<uint32_t>::max() - 100u;
    SafetyCore c(true); arm(c, start);
    assert(c.receive(command(MessageType::Velocity, 3, 150), start));
    ranges(c, start + 150u);
    ranges(c, start + 249u);
    assert(c.output(start + 249u).vx_mm_s == 100);
    stationary(c, start + 250u); assert(c.faults() & FaultWatchdog);
    SafetyCore sensor(true); arm(sensor, start);
    assert(sensor.output(start + 199u).enabled);
    stationary(sensor, start + 200u); assert(sensor.faults() & FaultSensor);
}

class TestEchoHal : public UltrasonicHal {
public:
    bool allow_begin;
    EchoPoll result;
    unsigned begins;
    unsigned cancels;
    unsigned busy;  // bit per sensor
    std::size_t last_sensor;
    uint16_t clearance;
    std::size_t refuse_sensor;  // begin() fails for this one sensor (kSensorCount = none)
    std::size_t silent_sensor;  // poll() stays Pending for this one sensor
    TestEchoHal() : allow_begin(true), result(EchoPoll::Pending), begins(0), cancels(0),
                    busy(0), last_sensor(0), clearance(1200), refuse_sensor(kSensorCount),
                    silent_sensor(kSensorCount) {}
    bool begin(std::size_t sensor, uint32_t) override {
        assert(sensor < kSensorCount && !(busy & (1u << sensor)));
        ++begins; last_sensor = sensor;
        const bool ok = allow_begin && sensor != refuse_sensor;
        if (ok) busy |= 1u << sensor;
        return ok;
    }
    EchoPoll poll(std::size_t sensor, uint32_t, uint16_t& mm) override {
        assert(busy & (1u << sensor)); mm = clearance;
        return sensor == silent_sensor ? EchoPoll::Pending : result;
    }
    void cancel(std::size_t sensor) override {
        assert(sensor < kSensorCount); busy &= ~(1u << sensor); ++cancels;
    }
};
void testScheduler() {
    ++tests;
    assert(kSensorGroups == 4 && UltrasonicScheduler::sensorOf(0, 1) == 4 && UltrasonicScheduler::sensorOf(3, 1) == 7);
    SafetyCore c(true); arm(c, 0);
    TestEchoHal hal; UltrasonicScheduler scheduler(hal, c);
    scheduler.poll(0); assert(scheduler.active() && hal.begins == 2 && hal.busy == 0x11);
    scheduler.poll(24); assert(scheduler.active());
    hal.result = EchoPoll::ValidClearance;
    scheduler.poll(25); assert(!scheduler.active() && hal.busy == 0);
    stationary(c, 25); assert(c.faults() & FaultSensor); // Late echo not clear.
    scheduler.poll(29); assert(hal.begins == 2);
    scheduler.poll(30); assert(hal.begins == 4 && hal.busy == 0x22);
    scheduler.poll(31); assert(!scheduler.active());
    for (unsigned group = 2; group < 6; ++group) {
        const uint32_t now = 60 + (group - 2) * 30;
        scheduler.poll(now); assert(hal.busy == (0x11u << (group % kSensorGroups)));
        scheduler.poll(now + 1); assert(!scheduler.active());
    }
    assert(hal.begins == 12 && hal.cancels == 12);

    // A full round of valid pairs keeps all eight fresh: 4 x 30 ms = 120 ms < 200 ms.
    SafetyCore round(true); arm(round, 0);
    TestEchoHal good; good.result = EchoPoll::ValidClearance;
    UltrasonicScheduler cycle(good, round);
    assert(round.receive(command(MessageType::Velocity, 3, 50), 0));
    for (uint32_t t = 0; t <= 600; ++t) {
        if (t % 100 == 0 && t) assert(round.receive(command(MessageType::Velocity, 3 + t / 100, 50), t));
        cycle.poll(t);
        assert(round.output(t).enabled);
    }
    assert(round.statusReport(600).valid_mask == 0xff);

    // One member silent: its partner reports, the silent one times out invalid.
    SafetyCore half(true); arm(half, 0);
    TestEchoHal one; one.result = EchoPoll::ValidClearance; one.silent_sensor = 4;
    UltrasonicScheduler partial(one, half);
    partial.poll(0); partial.poll(1);
    assert(partial.active() && one.busy == 0x10 && !(half.faults() & FaultSensor));
    partial.poll(25); assert(!partial.active() && one.busy == 0);
    stationary(half, 25); assert(half.faults() & FaultSensor);

    SafetyCore failed(true); arm(failed, 0);
    TestEchoHal beginfail; beginfail.allow_begin = false;
    UltrasonicScheduler failure(beginfail, failed); failure.poll(0);
    assert(!failure.active()); stationary(failed, 0);
    SafetyCore refused(true); arm(refused, 0);
    TestEchoHal refuse; refuse.refuse_sensor = 4; refuse.result = EchoPoll::ValidClearance;
    UltrasonicScheduler oneFails(refuse, refused); oneFails.poll(0);
    assert(oneFails.active() && refuse.busy == 0x01);
    stationary(refused, 0); assert(refused.faults() & FaultSensor);
    oneFails.poll(1); assert(!oneFails.active());
    SafetyCore explicit_invalid(true); arm(explicit_invalid, 0);
    TestEchoHal bad; bad.result = EchoPoll::Invalid;
    UltrasonicScheduler invalid(bad, explicit_invalid); invalid.poll(0); invalid.poll(1);
    stationary(explicit_invalid, 1);

    const uint32_t start = std::numeric_limits<uint32_t>::max() - 10u;
    SafetyCore wrap(true); arm(wrap, start);
    TestEchoHal pending; UltrasonicScheduler wrapping(pending, wrap);
    wrapping.poll(start); wrapping.poll(start + 24u); assert(wrapping.active());
    wrapping.poll(start + 25u); assert(!wrapping.active()); stationary(wrap, start + 25u);
    wrapping.poll(start + 29u); assert(pending.begins == 2);
    wrapping.poll(start + 30u); assert(pending.begins == 4);

    SafetyCore disabled;
    DisabledUltrasonicHal none;
    UltrasonicScheduler unavailable(none, disabled); unavailable.poll(0);
    assert(!unavailable.active()); stationary(disabled, 0);
}
void testTransientAndLateReadings() {
    ++tests;
    for (unsigned mode = 0; mode < 5; ++mode) {
        SafetyCore c(true); arm(c, 0);
        assert(c.receive(command(MessageType::Velocity, 3, 100), 0));
        ClearanceReading r;
        r.valid = mode != 0; r.clearance_mm = mode == 1 ? 500 : 1200;
        r.measured_at_ms = mode == 2 ? 101 : 100;
        const uint32_t now = mode == 4 ? 200 : 100;
        assert(c.output(100).enabled && c.faults() == 0);
        c.updateClearance(mode == 3 ? kSensorCount : 0, r, now);
        stationary(c, now);
        assert(c.latched());
        assert(c.faults() == (mode == 1 ? FaultObstacle : FaultSensor));
        ranges(c, now);
        stationary(c, now);
    }
    for (unsigned wrap = 0; wrap < 2; ++wrap) {
        const uint32_t start = wrap ? 0xffffff80u : 0;
        SafetyCore c(true); arm(c, start);
        assert(c.receive(command(MessageType::Velocity, 3, 100), start));
        ranges(c, start + 200u);
        assert(c.latched()); stationary(c, start + 200u);
        assert(c.faults() & FaultSensor);
    }
}

uint32_t trueEnvelopeCeil(int32_t vx, int32_t vy, int32_t w, uint32_t radius) {
    // Independent floating-point oracle (double is exact for these magnitudes up to rounding).
    const double t = std::sqrt(static_cast<double>(vx) * vx + static_cast<double>(vy) * vy) * 1000.0;
    return static_cast<uint32_t>(std::ceil(t - 1e-6)) + static_cast<uint32_t>(w < 0 ? -w : w) * radius;
}
void testEnvelopeLimits() {
    ++tests;
    assert(ceilSqrt(0) == 0 && ceilSqrt(1) == 1 && ceilSqrt(2) == 2 && ceilSqrt(4) == 2 && ceilSqrt(5) == 3);
    assert(ceilSqrt(0xfffffffe00000001ull) == 0xffffffffu);  // (2^32-1)^2, top of the domain
    assert(ceilSqrt(4500000000ull * 10) == 212133u);  // ceil(sqrt(4.5e10)) = 212133 (212132.03...)
    assert(envelopeSpeedUmS(150, -150, -300, 689) == 212133u + 300u * 689u);
    assert(envelopeSpeedUmS(-80, 0, 0, 0) == 80000u && envelopeSpeedUmS(0, 60, 0, 0) == 60000u);
    const uint16_t radii[] = {1, 300, 350, 689, 1000, 65535};
    const int16_t axes[] = {-150, -100, -1, 0, 1, 79, 80, 150};
    const int16_t angulars[] = {-300, -1, 0, 1, 300};
    for (std::size_t r = 0; r < sizeof radii / sizeof radii[0]; ++r)
    for (std::size_t x = 0; x < sizeof axes / sizeof axes[0]; ++x)
    for (std::size_t y = 0; y < sizeof axes / sizeof axes[0]; ++y)
    for (std::size_t w = 0; w < sizeof angulars / sizeof angulars[0]; ++w)
    for (unsigned near = 0; near < 2; ++near) {
        const int16_t vx = axes[x], vy = axes[y], om = angulars[w];
        assert(envelopeSpeedUmS(vx, vy, om, radii[r]) == trueEnvelopeCeil(vx, vy, om, radii[r]));
        SafetyCore c(true, radii[r]); arm(c, 0);
        assert(c.receive(holo(3, vx, vy, om), 0));
        ranges(c, 0, near ? 800 : 801);
        const MotionOutput out = c.output(0);
        const uint32_t limit = near ? 80000u : 100000u;
        assert(out.enabled);
        assert(envelopeSpeedUmS(out.vx_mm_s, out.vy_mm_s, out.angular_mrad_s, radii[r]) <= limit);
        // Same signs, never larger, and unchanged when already inside the limit.
        assert(out.vx_mm_s * vx >= 0 && out.vy_mm_s * vy >= 0 && out.angular_mrad_s * om >= 0);
        assert(std::abs(out.vx_mm_s) <= std::abs(vx) && std::abs(out.vy_mm_s) <= std::abs(vy) &&
               std::abs(out.angular_mrad_s) <= std::abs(om));
        if (envelopeSpeedUmS(vx, vy, om, radii[r]) <= limit)
            assert(out.vx_mm_s == vx && out.vy_mm_s == vy && out.angular_mrad_s == om);
    }
    // Pure lateral and diagonal reverse are scaled like any other direction.
    SafetyCore side(true, 689); arm(side, 0);
    assert(side.receive(holo(3, 0, 150, 0), 0));
    assert(side.output(0).vy_mm_s == 100 && side.output(0).vx_mm_s == 0);
    assert(side.receive(holo(4, -150, -150, 0), 1));
    assert(side.output(1).vx_mm_s == -70 && side.output(1).vy_mm_s == -70);  // 150*100000/212133
    SafetyCore unknown(true); arm(unknown, 0);
    assert(unknown.receive(holo(3, 0, 100, 0), 0));  // radius 0 still allows translation
    assert(!unknown.receive(command(MessageType::Velocity, 4, 0, 1), 0));
    assert(unknown.lastSequence() == 3 && (unknown.faults() & FaultMotionLimit));
    stationary(unknown, 0);
}

void testRejectedCommandsLatch() {
    ++tests;
    for (unsigned kind = 0; kind < 9; ++kind) {
        SafetyCore c(true); arm(c, 0);
        assert(c.receive(command(MessageType::Velocity, 3, 100), 0));
        Frame bad = command(MessageType::Velocity, 4);
        switch (kind) {
        case 0: bad.version = 1; break;
        case 1: bad.payload_length = 4; break;
        case 2: bad.type = MessageType::Status; break;
        case 3: bad.session = kSession + 1; break;
        case 4: bad.sequence = 3; break;
        case 5: writeI16LE(bad.payload, -151); break;
        case 6: writeI16LE(bad.payload + 4, 301); break;
        case 7: writeI16LE(bad.payload + 2, -151); break;
        default: bad.session = 0; break;
        }
        assert(!c.receive(bad, 100));
        assert(c.lastSequence() == 3 && c.commandFresh(249) && !c.commandFresh(250));
        stationary(c, 100);
        assert(c.receive(command(MessageType::Velocity, 4, 100), 101));
        stationary(c, 101);
    }
    SafetyCore c(true); arm(c, 0);
    assert(!c.establishSession(kSession)); stationary(c, 0);
}

void testParserFaultsAndEmbeddedMagic() {
    ++tests;
    for (unsigned mode = 0; mode < 5; ++mode) {
        SafetyCore c(true); arm(c, 0);
        assert(c.receive(command(MessageType::Velocity, 3, 100), 0));
        uint8_t bytes[kMaxFrameSize] = {};
        const std::size_t size = encodeFrame(command(MessageType::Velocity, 4, 100), bytes, sizeof bytes);
        switch (mode) {
        case 0: bytes[size - 1] ^= 1; break;
        case 1: bytes[2] = 1; rawCrc(bytes, size); break;
        case 2: bytes[4] = 0xff; bytes[5] = 0xff; break;
        case 3: bytes[14] = 151; rawCrc(bytes, size); break;
        default: bytes[3] = 4; rawCrc(bytes, size); break;
        }
        StreamParser parser; Frame decoded;
        bool fault = false;
        for (std::size_t i = 0; i < size; ++i) {
            const bool accepted = parser.push(bytes[i], decoded);
            if (parser.takeFault()) { fault = true; c.protocolFault(); }
            assert(!accepted);
        }
        assert(fault && !parser.takeFault());
        stationary(c, 100);
        assert(c.lastSequence() == 3);
    }
    const uint32_t values[] = {0x00005aa5u, 0x005aa500u, 0x5aa50000u, 0x035a5aa5u};
    for (std::size_t s = 0; s < sizeof values / sizeof values[0]; ++s) {
        for (std::size_t q = 0; q < sizeof values / sizeof values[0]; ++q) {
            uint8_t bytes[kMaxFrameSize] = {};
            const std::size_t size = encodeFrame(command(MessageType::Velocity, values[q], 150, -300, values[s]), bytes, sizeof bytes);
            StreamParser parser; Frame decoded;
            unsigned accepted = 0;
            for (std::size_t i = 0; i < size; ++i) {
                if (parser.push(bytes[i], decoded)) ++accepted;
                assert(!parser.takeFault());
            }
            assert(accepted == 1 && decoded.sequence == values[q] && decoded.session == values[s]);
        }
    }
}

void testSchedulerFreshnessAndFailures() {
    ++tests;
    SafetyCore c(true); arm(c, 0);
    TestEchoHal hal; hal.result = EchoPoll::ValidClearance;
    UltrasonicScheduler scheduler(hal, c);
    scheduler.poll(10); scheduler.poll(34);  // group 0 = sensors 0 and 4, measured at 10
    for (std::size_t i = 1; i < kSensorCount; ++i) {
        if (i == 4) continue;
        ClearanceReading r; r.valid = true; r.clearance_mm = 1200; r.measured_at_ms = 150;
        c.updateClearance(i, r, 150);
    }
    assert(c.output(209).enabled);
    stationary(c, 210);
    assert(c.faults() & FaultSensor);

    SafetyCore unexpected(true); arm(unexpected, 0);
    TestEchoHal bad; bad.result = static_cast<EchoPoll>(99);
    UltrasonicScheduler invalid(bad, unexpected);
    invalid.poll(0); invalid.poll(1);
    assert(!invalid.active() && bad.cancels == 2);
    stationary(unexpected, 1);

    SafetyCore late(true); arm(late, 0);
    TestEchoHal slow; slow.result = EchoPoll::ValidClearance;
    UltrasonicScheduler delayed(slow, late);
    delayed.poll(0); delayed.poll(1000);
    assert(!delayed.active() && slow.begins == 2 && slow.cancels == 2);
    stationary(late, 1000);
    delayed.poll(1004); assert(slow.begins == 2);
    delayed.poll(1005); assert(slow.begins == 4);
}
void testExpiredStateNeverRevives() {
    ++tests;
    SafetyCore motion(true); arm(motion, 0);
    ranges(motion, 150);
    ranges(motion, 249);
    motion.tick(250);
    assert(motion.faults() & FaultWatchdog);
    const uint32_t steps[] = {0x40000000u, 0x80000000u, 0xc0000000u, 0u};
    for (std::size_t i = 0; i < sizeof steps / sizeof steps[0]; ++i) motion.tick(steps[i]);
    assert(!motion.commandFresh(0));
    ranges(motion, 0);
    assert(!motion.localClearFault(0));
    assert(motion.receive(command(MessageType::Velocity, 3), 0));
    assert(motion.localClearFault(0));
    stationary(motion, 0);

    SafetyCore sensor(true); arm(sensor, 0);
    sensor.tick(200);
    assert(sensor.faults() & FaultSensor);
    for (std::size_t i = 0; i < sizeof steps / sizeof steps[0]; ++i) sensor.tick(steps[i]);
    assert(sensor.receive(command(MessageType::Velocity, 3), 0));
    assert(!sensor.localClearFault(0));
    ranges(sensor, 0);
    assert(sensor.localClearFault(0));
    stationary(sensor, 0);

    SafetyCore future(true); arm(future, 0);
    ClearanceReading r; r.valid = true; r.clearance_mm = 1200; r.measured_at_ms = 101;
    future.updateClearance(0, r, 100);
    assert(future.faults() & FaultSensor);
    assert(!future.localClearFault(101));
}

void testLostFramingStopsMotion() {
    ++tests;
    for (unsigned damaged = 0; damaged < 3; ++damaged) {
        SafetyCore c(true); arm(c, 0);
        assert(c.receive(command(MessageType::Velocity, 3, 100), 0));
        assert(c.output(100).enabled && c.faults() == 0);
        StreamParser parser; Frame decoded;
        uint8_t bytes[kMaxFrameSize] = {};
        const std::size_t size = encodeFrame(command(MessageType::Stop, 4), bytes, sizeof bytes);
        if (damaged < 2) bytes[damaged] ^= 1;
        else {
            assert(!parser.push(0, decoded));
            if (parser.takeFault()) c.protocolFault();
        }
        for (std::size_t i = 0; i < size; ++i) {
            const bool accepted = parser.push(bytes[i], decoded);
            if (parser.takeFault()) c.protocolFault();
            if (accepted) c.receive(decoded, 100);
        }
        assert(c.faults() & FaultProtocol);
        stationary(c, 100);
        const std::size_t next = encodeFrame(command(MessageType::Velocity, 5, 100), bytes, sizeof bytes);
        unsigned accepted_count = 0;
        for (std::size_t i = 0; i < next; ++i) {
            const bool accepted = parser.push(bytes[i], decoded);
            if (parser.takeFault()) c.protocolFault();
            if (accepted) { assert(c.receive(decoded, 101)); ++accepted_count; }
        }
        assert(accepted_count == 1);
        stationary(c, 101);
    }
}

void testTriggerIsolation() {
    ++tests;
    for (unsigned wrap = 0; wrap < 2; ++wrap) {
        const uint32_t start = wrap ? 0xfffffff0u : 0;
        SafetyCore c(true); arm(c, start);
        TestEchoHal hal; hal.result = EchoPoll::ValidClearance;
        UltrasonicScheduler scheduler(hal, c);
        scheduler.poll(start);
        scheduler.poll(start + 1u);
        assert(!scheduler.active() && hal.cancels == 2);
        scheduler.poll(start + 6u);
        assert(hal.begins == 2);
        scheduler.poll(start + 29u);
        assert(hal.begins == 2);
        scheduler.poll(start + 30u);
        assert(hal.begins == 4 && hal.last_sensor == 5 && scheduler.nextGroup() == 1);
    }
}
}  // namespace

// ---------- protocol v1.1 remote start (unchanged in v2) ----------
SafetyInputs remoteInputs(bool key = true, bool receiver = true, bool released = true) {
    SafetyInputs inputs;
    // Synthetic inputs are ONLY in native tests, never production HAL.
    inputs.hal_ready = true; inputs.physical_stop_released = released; inputs.motor_fault_clear = true;
    inputs.remote_start_key = key; inputs.estop_receiver_online = receiver;
    return inputs;
}
void remoteReady(SafetyCore& c, uint32_t now, const SafetyInputs& inputs) {
    ranges(c, now);
    c.setInputs(inputs, now);
    assert(c.establishSession(kSession));
}

void testStatusGolden() {
    ++tests;
    // Same bytes as tests/check_vectors.py and nav-core CoreChecks (three independent encoders).
    const uint8_t golden[] = {
        0xa5,0x5a,0x02,0x04,0x30,0x00,0x07,0x00,0x00,0x00,0x44,0x33,0x22,0x11,0x03,0x37,0x02,0x01,0x01,0x00,0xf4,0x01,0x20,0x03,0xff,0xff,0x00,0x00,0xb0,0x04,0xa0,0x0f,0xfa,0x00,0xfd,0x02,0xfb,0xff,0xff,0xff,0x70,0x11,0x01,0x00,0x00,0x00,0x00,0x80,0xff,0xff,0xff,0x7f,0xfe,0xff,0xff,0xff,0x51,0xff,0xff,0x7f,0x00,0x80,0xe7,0xe5
    };
    StatusReport r;
    r.state = StatusRunning; r.flags = 0x37; r.faults = 0x0102;
    const uint16_t clearance[kStatusClearances] = {1, 500, 800, 65535, 0, 1200, 4000, 250};
    for (std::size_t i = 0; i < kStatusClearances; ++i) r.clearance_mm[i] = clearance[i];
    r.valid_mask = 0xfd; r.bumper_mask = 0x02;
    const int32_t encoders[kWheelCount] = {-5, 70000, std::numeric_limits<int32_t>::min(), std::numeric_limits<int32_t>::max()};
    for (std::size_t i = 0; i < kWheelCount; ++i) r.encoder[i] = encoders[i];
    r.mcu_ms = 0xfffffffeu;
    r.pitch_mrad = -175; r.roll_mrad = 32767; r.yaw_rate_mrad_s = -32768;
    uint8_t bytes[kMaxFrameSize] = {};
    assert(sizeof golden == kHeaderSize + kStatusPayload + 2 && sizeof golden <= kMaxFrameSize);
    assert(encodeStatus(r, 7, kSession, bytes, sizeof bytes) == sizeof golden);
    assert(std::memcmp(bytes, golden, sizeof golden) == 0);
    assert(encodeStatus(r, 7, 0, bytes, sizeof bytes) == 0);
    assert(encodeStatus(r, 7, kSession, bytes, sizeof golden - 1) == 0);
    // A STATUS frame is never accepted by the MCU as a command.
    Frame decoded;
    assert(!decodeFrame(golden, sizeof golden, decoded));
    const uint8_t clear[] = {0xa5,0x5a,0x02,0x05,0x00,0x00,0x05,0x00,0x00,0x00,0x44,0x33,0x22,0x11,0xaf,0x19};
    const uint8_t start[] = {0xa5,0x5a,0x02,0x06,0x00,0x00,0x06,0x00,0x00,0x00,0x44,0x33,0x22,0x11,0x20,0xa9};
    assert(decodeFrame(clear, sizeof clear, decoded) && decoded.type == MessageType::ClearRequest);
    assert(encodeFrame(decoded, bytes, sizeof bytes) == sizeof clear && std::memcmp(bytes, clear, sizeof clear) == 0);
    assert(decodeFrame(start, sizeof start, decoded) && decoded.type == MessageType::StartRequest);
}

void testRemoteStartSequence() {
    ++tests;
    SafetyCore c(false, 689, true);
    remoteReady(c, 0, remoteInputs());
    assert(c.statusReport(0).state == StatusLocked);
    assert(c.receive(command(MessageType::Velocity, 1), 0));
    assert(c.receive(command(MessageType::ClearRequest, 2), 0));
    assert(!c.latched());
    StatusReport r = c.statusReport(0);
    assert(r.state == StatusIdle && r.faults == 0);
    assert((r.flags & (FlagRemoteStartKey | FlagEstopReceiverOnline | FlagEstopReleased | FlagHalReady)) ==
           (FlagRemoteStartKey | FlagEstopReceiverOnline | FlagEstopReleased | FlagHalReady));
    assert(r.valid_mask == 0xff && r.bumper_mask == 0);
    assert(c.receive(command(MessageType::Velocity, 3), 40));
    assert(c.receive(command(MessageType::ArmRequest, 4), 40));
    assert(c.statusReport(40).state == StatusArmed);
    stationary(c, 40);
    assert(c.receive(command(MessageType::StartRequest, 5), 40));
    assert(c.armed() && c.statusReport(40).state == StatusRunning);
    assert(c.receive(command(MessageType::Velocity, 6, 80, 0), 80));
    assert(c.output(80).enabled && c.output(80).vx_mm_s == 80);
    // CLEAR/START never refresh the watchdog (ranges kept fresh so only the watchdog can trip).
    ranges(c, 150);
    assert(c.armed());
    assert(c.receive(command(MessageType::StartRequest, 7), 300));
    stationary(c, 330);
    assert(c.latched() && (c.faults() & FaultWatchdog));
}

void testRemoteStartRefused() {
    ++tests;
    const SafetyInputs cases[] = {remoteInputs(false, true, true), remoteInputs(true, false, true), remoteInputs(true, true, false)};
    for (const SafetyInputs& inputs : cases) {
        SafetyCore c(false, 689, true);
        remoteReady(c, 0, inputs);
        assert(c.receive(command(MessageType::Velocity, 1), 0));
        assert(c.receive(command(MessageType::ClearRequest, 2), 0));
        assert(c.latched());
        stationary(c, 0);
    }
    // Disabled by construction: requests are accepted structurally but change nothing.
    SafetyCore off(false, 689, false);
    remoteReady(off, 0, remoteInputs());
    assert(off.receive(command(MessageType::Velocity, 1), 0));
    assert(off.receive(command(MessageType::ClearRequest, 2), 0));
    assert(off.latched());
    // START without a prior CLEAR + ARM is ignored; a moving command is not "fresh zero".
    SafetyCore c(false, 689, true);
    remoteReady(c, 0, remoteInputs());
    assert(c.receive(command(MessageType::Velocity, 1), 0));
    assert(c.receive(command(MessageType::StartRequest, 2), 0));
    assert(c.latched() && !c.armed());
    assert(c.receive(command(MessageType::ClearRequest, 3), 0));
    assert(c.receive(command(MessageType::Velocity, 4), 10));
    assert(c.receive(command(MessageType::ArmRequest, 5), 10));
    assert(c.receive(command(MessageType::Velocity, 6, 50, 0), 20));
    assert(c.receive(command(MessageType::StartRequest, 7), 20));
    assert(!c.armed());
}

void testRemoteConditionsLostWhileRunning() {
    ++tests;
    for (int which = 0; which < 3; ++which) {
        SafetyCore c(false, 689, true);
        remoteReady(c, 0, remoteInputs());
        assert(c.receive(command(MessageType::Velocity, 1), 0));
        assert(c.receive(command(MessageType::ClearRequest, 2), 0));
        assert(c.receive(command(MessageType::ArmRequest, 3), 0));
        assert(c.receive(command(MessageType::StartRequest, 4), 0));
        assert(c.receive(command(MessageType::Velocity, 5, 60, 0), 20));
        assert(c.output(20).enabled);
        SafetyInputs lost = remoteInputs(which != 0, which != 1, which != 2);
        c.setInputs(lost, 30);
        stationary(c, 30);
        assert(c.latched());
        // Restoring the condition never resumes motion by itself.
        c.setInputs(remoteInputs(), 40);
        assert(c.receive(command(MessageType::Velocity, 6, 60, 0), 40));
        stationary(c, 40);
    }
}

// ---------- protocol v2: holonomic motion, bumpers, mecanum wheels ----------
void testHolonomicCommands() {
    ++tests;
    SafetyCore c(true, 689); arm(c, 0);
    assert(c.receive(holo(3, -60, 40, 0), 0));  // reverse + left
    MotionOutput out = c.output(0);
    assert(out.enabled && out.vx_mm_s == -60 && out.vy_mm_s == 40 && out.angular_mrad_s == 0);
    assert(c.receive(holo(4, 0, -90, 0), 10));  // pure right strafe
    out = c.output(10);
    assert(out.vx_mm_s == 0 && out.vy_mm_s == -90);
    // A lateral-only command is not "fresh zero": it cannot be used to clear or start.
    SafetyCore z(true, 689); ready(z, 0);
    assert(z.receive(holo(1, 0, 1, 0), 0));
    assert(!z.localClearFault(0));
    assert(z.receive(holo(2, 0, 0, 0), 0));
    assert(z.localClearFault(0));
    assert(z.receive(command(MessageType::ArmRequest, 3), 0));
    assert(z.receive(holo(4, 0, -1, 0), 0));
    assert(!z.physicalStart(0));
}

void testBumperLatches() {
    ++tests;
    for (unsigned bit = 0; bit < 8; ++bit) {
        SafetyCore c(true, 689); arm(c, 0);
        assert(c.receive(holo(3, 80, 0, 0), 0));
        assert(c.output(0).enabled);
        SafetyInputs pressed;
        pressed.hal_ready = true; pressed.physical_stop_released = true; pressed.motor_fault_clear = true;
        pressed.bumper_mask = static_cast<uint8_t>(1u << bit);
        c.setInputs(pressed, 10);
        stationary(c, 10);
        assert(c.latched() && (c.faults() & FaultCollision));
        assert(static_cast<unsigned>(c.statusReport(10).bumper_mask) == (1u << bit));
        // Clear refused while pressed; releasing never resumes by itself.
        assert(c.receive(holo(4, 0, 0, 0), 20));
        assert(!c.localClearFault(20));
        pressed.bumper_mask = 0;
        c.setInputs(pressed, 30);
        assert(c.receive(holo(5, 80, 0, 0), 30));
        stationary(c, 30);
        assert(c.receive(holo(6, 0, 0, 0), 40));
        assert(c.localClearFault(40));
        stationary(c, 40);
    }
}

void testMecanumInverse() {
    ++tests;
    const uint16_t lever = 400;  // lx + ly in mm
    WheelTargets t = mecanumInverse(100, 0, 0, lever, 1000);
    for (std::size_t i = 0; i < kWheelCount; ++i) assert(t.mm_s[i] == 100);
    t = mecanumInverse(0, 100, 0, lever, 1000);  // left strafe
    assert(t.mm_s[0] == -100 && t.mm_s[1] == 100 && t.mm_s[2] == 100 && t.mm_s[3] == -100 && !t.scaled);
    t = mecanumInverse(0, 0, 250, lever, 1000);  // CCW: right side forward
    assert(t.mm_s[0] == -100 && t.mm_s[1] == 100 && t.mm_s[2] == -100 && t.mm_s[3] == 100);
    // Forward kinematics (independent formula) recovers the command when not scaled.
    const int16_t cases[][3] = {{50, -30, 100}, {-150, 150, -300}, {0, 0, 0}, {120, 80, -200}};
    for (std::size_t k = 0; k < sizeof cases / sizeof cases[0]; ++k) {
        t = mecanumInverse(cases[k][0], cases[k][1], cases[k][2], lever, 1000);
        const int32_t fl = t.mm_s[0], fr = t.mm_s[1], rl = t.mm_s[2], rr = t.mm_s[3];
        assert((fl + fr + rl + rr) / 4 == cases[k][0]);
        assert((-fl + fr + rl - rr) / 4 == cases[k][1]);
        assert((-fl + fr - rl + rr) * 1000 / (4 * lever) == cases[k][2]);
    }
    // Saturation scales all four by one factor: direction (ratios) kept, peak at the limit.
    t = mecanumInverse(150, 150, 300, lever, 200);  // raw {-120, 420, 180, 120}
    assert(t.scaled && t.mm_s[1] == 200);
    assert(t.mm_s[0] == -57 && t.mm_s[2] == 85 && t.mm_s[3] == 57);
    for (std::size_t i = 0; i < kWheelCount; ++i) assert(t.mm_s[i] <= 200 && t.mm_s[i] >= -200);
    t = mecanumInverse(-150, -150, -300, lever, 200);
    assert(t.mm_s[1] == -200 && t.mm_s[0] == 57);
    t = mecanumInverse(10, 0, 0, lever, 0);
    for (std::size_t i = 0; i < kWheelCount; ++i) assert(t.mm_s[i] == 0);
}

void testWheelPi() {
    ++tests;
    // First-order plant: speed follows duty with gain 0.5 mm/s per permille and tau 0.1 s.
    WheelPi pi(1.0f, 8.0f, 1.6f, 1000);
    float speed = 0.0f;
    for (unsigned step = 0; step < 200; ++step) {  // 2 s at 100 Hz
        const int16_t duty = pi.update(150.0f, speed, 0.01f);
        assert(duty >= -1000 && duty <= 1000);
        speed += (0.5f * duty - speed) * 0.1f;
    }
    assert(std::fabs(speed - 150.0f) < 3.0f);
    // Saturation: an unreachable target must not wind the integral beyond the output range.
    WheelPi sat(1.0f, 50.0f, 0.0f, 300);
    for (unsigned step = 0; step < 1000; ++step) assert(sat.update(5000.0f, 0.0f, 0.01f) == 300);
    assert(sat.integral() <= 300.0f);
    // Once the target drops the output leaves saturation immediately (no wind-up tail).
    assert(sat.update(0.0f, 0.0f, 0.01f) < 300);
    // Invalid dt resets and outputs zero (stalled loop, clock jump, NaN).
    WheelPi guard(1.0f, 10.0f, 1.0f, 1000);
    assert(guard.update(100.0f, 0.0f, 0.01f) > 0);
    assert(guard.update(100.0f, 0.0f, 0.0f) == 0 && guard.integral() == 0.0f);
    assert(guard.update(100.0f, 0.0f, 0.5f) == 0);
    assert(guard.update(100.0f, 0.0f, std::nanf("")) == 0);
    WheelPi idle(1.0f, 10.0f, 1.0f, 1000);
    assert(idle.update(0.0f, 0.0f, 0.01f) == 0);
    WheelPi negative(1.0f, 10.0f, 1.0f, -5);
    assert(negative.update(100.0f, 0.0f, 0.01f) == 0);
}

void testTiltLatches() {
    ++tests;
    const uint16_t limit = 175;  // 10 degrees
    ImuReading level; level.valid = true; level.measured_at_ms = 0;
    // Without an IMU reading the core refuses to clear at all.
    SafetyCore blind(true, 689, false, limit); ready(blind, 0);
    assert(blind.receive(holo(1, 0, 0, 0), 0));
    assert(!blind.localClearFault(0) && (blind.faults() & FaultTilt));
    const int16_t cases[][2] = {{176, 0}, {-176, 0}, {0, 176}, {0, -176}};
    for (std::size_t k = 0; k < 4; ++k) {
        SafetyCore c(true, 689, false, limit);
        ready(c, 0); c.updateImu(level, 0);
        assert(c.receive(holo(1, 0, 0, 0), 0) && c.localClearFault(0));
        assert(c.receive(command(MessageType::ArmRequest, 2), 0) && c.physicalStart(0));
        assert(c.receive(holo(3, 80, 0, 0), 10));
        ImuReading edge = level; edge.measured_at_ms = 10; edge.pitch_mrad = 175; edge.roll_mrad = -175;
        c.updateImu(edge, 10);
        assert(c.output(10).enabled);  // exactly at the limit is still allowed
        ImuReading tipped = level; tipped.measured_at_ms = 20;
        tipped.pitch_mrad = cases[k][0]; tipped.roll_mrad = cases[k][1];
        c.updateImu(tipped, 20);
        stationary(c, 20);
        assert(c.latched() && (c.faults() & FaultTilt));
        // Levelling out again never resumes by itself.
        ImuReading back = level; back.measured_at_ms = 30; c.updateImu(back, 30);
        assert(c.receive(holo(4, 80, 0, 0), 30)); stationary(c, 30);
    }
    // A stale or invalid IMU latches too.
    SafetyCore stale(true, 689, false, limit); ready(stale, 0); stale.updateImu(level, 0);
    assert(stale.receive(holo(1, 0, 0, 0), 0) && stale.localClearFault(0));
    stale.tick(199); assert(!(stale.faults() & FaultTilt));
    stale.tick(200); assert(stale.faults() & FaultTilt);
    // STATUS carries attitude only while the reading is valid and fresh.
    SafetyCore s(true, 689, false, limit); ready(s, 0);
    ImuReading a = level; a.pitch_mrad = 12; a.roll_mrad = -7; a.yaw_rate_mrad_s = 33; s.updateImu(a, 0);
    StatusReport r = s.statusReport(10);
    assert((r.flags & FlagImuValid) && r.pitch_mrad == 12 && r.roll_mrad == -7 && r.yaw_rate_mrad_s == 33);
    r = s.statusReport(250);
    assert(!(r.flags & FlagImuValid) && r.pitch_mrad == 0);
    // tilt_limit 0 (no IMU fitted) keeps the previous behaviour.
    SafetyCore none(true, 689); ready(none, 0);
    assert(none.receive(holo(1, 0, 0, 0), 0) && none.localClearFault(0));
}

// ---------- four-wheel skid-steer validation chassis ----------
SafetyConfig skidConfig() {
    SafetyConfig c;
    c.envelope_radius_mm = 320; c.remote_clear_enabled = true; c.holonomic = false;
    c.installed_ranges = 0xB7;  // FL FR RF BR BL LF (no RR, no LB)
    return c;
}
void skidReady(SafetyCore& c, uint32_t now) {
    for (std::size_t i = 0; i < kSensorCount; ++i) {
        if (!c.installed(i)) continue;
        ClearanceReading r; r.valid = true; r.clearance_mm = 1200; r.measured_at_ms = now;
        c.updateClearance(i, r, now);
    }
    SafetyInputs inputs; inputs.hal_ready = true; inputs.physical_stop_released = true; inputs.motor_fault_clear = true;
    c.setInputs(inputs, now);
    assert(c.establishSession(kSession));
}
void testSkidInverse() {
    ++tests;
    WheelTargets t = skidInverse(80, 0, 450, 300);
    for (std::size_t i = 0; i < kWheelCount; ++i) assert(t.mm_s[i] == 80);
    t = skidInverse(0, 200, 450, 300);  // CCW on the spot: left back, right forward, 0.2*0.225 = 45 mm/s
    assert(t.mm_s[0] == -45 && t.mm_s[2] == -45 && t.mm_s[1] == 45 && t.mm_s[3] == 45 && !t.scaled);
    t = skidInverse(150, 300, 1000, 200);  // left 0, right 300 -> scaled to 200
    assert(t.scaled && t.mm_s[1] == 200 && t.mm_s[3] == 200 && t.mm_s[0] == 0);
    t = skidInverse(-150, -300, 1000, 200);
    assert(t.mm_s[1] == -200 && t.mm_s[0] == 0);
}
void testSkidRejectsLateral() {
    ++tests;
    SafetyCore c(skidConfig()); skidReady(c, 0);
    assert(c.receive(holo(1, 0, 0, 0), 0) && c.receive(holo(2, 80, 0, 100), 0));
    assert(!c.receive(holo(3, 0, 10, 0), 0));
    assert(c.latched() && (c.faults() & FaultMotionLimit) && c.lastSequence() == 2);
    SafetyCore holo_ok(true, 320); ready(holo_ok, 0);
    assert(holo_ok.receive(holo(1, 0, 10, 0), 0));  // the mecanum default still accepts lateral motion
}
void testInstalledRangesOnly() {
    ++tests;
    SafetyCore c(skidConfig()); skidReady(c, 0);
    assert(c.receive(holo(1, 0, 0, 0), 0));
    assert(c.receive(command(MessageType::ClearRequest, 2), 0) && !c.latched());  // RR and LB never reported: fine
    StatusReport r = c.statusReport(10);
    assert(r.valid_mask == 0xB7 && r.clearance_mm[3] == 0 && r.clearance_mm[6] == 0);
    // A missing fitted channel still stops; a reading on an unfitted channel is a wiring fault.
    SafetyCore stale(skidConfig()); skidReady(stale, 0);
    assert(stale.receive(holo(1, 0, 0, 0), 0) && stale.receive(command(MessageType::ClearRequest, 2), 0));
    stale.tick(200); assert(stale.latched() && (stale.faults() & FaultSensor));
    SafetyCore wrong(skidConfig()); skidReady(wrong, 0);
    assert(wrong.receive(holo(1, 0, 0, 0), 0) && wrong.receive(command(MessageType::ClearRequest, 2), 0));
    ClearanceReading rr; rr.valid = true; rr.clearance_mm = 1500; rr.measured_at_ms = 5;
    wrong.updateClearance(3, rr, 5); assert(wrong.latched() && (wrong.faults() & FaultSensor));
    // Slow zone and stop only look at fitted channels.
    SafetyCore run(skidConfig()); skidReady(run, 0);
    assert(run.receive(holo(1, 0, 0, 0), 0) && run.receive(command(MessageType::ClearRequest, 2), 0));
    assert(run.receive(command(MessageType::ArmRequest, 3), 0) && run.physicalStart(0));
    assert(run.receive(holo(4, 100, 0, 0), 10) && run.output(10).vx_mm_s == 100);
    ClearanceReading near; near.valid = true; near.clearance_mm = 700; near.measured_at_ms = 20;
    run.updateClearance(0, near, 20); assert(run.output(20).vx_mm_s == 80);
}
void testRemoteClearPhysicalStart() {
    ++tests;
    SafetyCore c(skidConfig()); skidReady(c, 0);
    assert(c.receive(holo(1, 30, 0, 0), 0) && c.receive(command(MessageType::ClearRequest, 2), 0) && c.latched());  // not zero
    assert(c.receive(holo(3, 0, 0, 0), 10) && c.receive(command(MessageType::ClearRequest, 4), 10) && !c.latched());
    assert(c.receive(command(MessageType::ArmRequest, 5), 10));
    assert(c.receive(command(MessageType::StartRequest, 6), 10) && !c.armed());  // the host can never start
    stationary(c, 10);
    assert(c.physicalStart(10) && c.armed());  // only the button on the robot
    // E-stop pressed: remote clear refused.
    SafetyCore e(skidConfig()); skidReady(e, 0);
    SafetyInputs pressed; pressed.hal_ready = true; pressed.motor_fault_clear = true; pressed.physical_stop_released = false;
    e.setInputs(pressed, 0);
    assert(e.receive(holo(1, 0, 0, 0), 0) && e.receive(command(MessageType::ClearRequest, 2), 0) && e.latched());
}
void testSchedulerSkipsUnfitted() {
    ++tests;
    SafetyCore c(skidConfig()); skidReady(c, 0);
    TestEchoHal hal; hal.result = EchoPoll::ValidClearance;
    UltrasonicScheduler s(hal, c);
    // Groups: 0 = {FL, BR}, 1 = {FR, BL}, 2 = {RF, LB}, 3 = {RR, LF}; LB and RR are not fitted.
    unsigned fired = 0;
    for (uint32_t t = 0; t <= 120; ++t) { const unsigned before = hal.begins; s.poll(t); fired += hal.begins - before; }
    assert(fired == 6 + 2);  // one full round of six fitted sensors, then the next round starts at 120
    assert(!(hal.busy & ((1u << 3) | (1u << 6))));
    assert(c.statusReport(120).valid_mask == 0xB7);
}

int main() {
#ifdef NDEBUG
#error "Native safety tests require enabled assert(). Do not define NDEBUG."
#endif
    testExpiredStateNeverRevives();
    testLostFramingStopsMotion();
    testTriggerIsolation();
    testGoldenAndCodec();
    testParser();
    testBootAndLocalEvents();
    testWatchdogBoundary();
    testInvalidFreshnessAndSequences();
    testBadCrcDoesNotRefresh();
    testStopAndRecovery();
    testClearanceBoundariesAndFaults();
    testTimeWrap();
    testScheduler();
    testTransientAndLateReadings();
    testEnvelopeLimits();
    testRejectedCommandsLatch();
    testParserFaultsAndEmbeddedMagic();
    testSchedulerFreshnessAndFailures();
    testStatusGolden();
    testRemoteStartSequence();
    testRemoteStartRefused();
    testRemoteConditionsLostWhileRunning();
    testHolonomicCommands();
    testBumperLatches();
    testMecanumInverse();
    testWheelPi();
    testTiltLatches();
    testSkidInverse();
    testSkidRejectsLateral();
    testInstalledRangesOnly();
    testRemoteClearPhysicalStart();
    testSchedulerSkipsUnfitted();
    std::printf("PASS: %u native assert test groups\n", tests);
    return 0;
}
