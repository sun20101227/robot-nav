#ifndef ROBOT_ULTRASONIC_HPP
#define ROBOT_ULTRASONIC_HPP

#include "safety.hpp"

namespace robot {

enum class EchoPoll { Pending, ValidClearance, Invalid };

// Concrete HAL owns asynchronous trigger timing/edge capture and converts a
// physical echo into calibrated robot-envelope NET clearance. Never claim Valid
// for timeout, absent echo, uncalibrated geometry, max-range or wiring failure.
class UltrasonicHal {
public:
    virtual ~UltrasonicHal() {}
    virtual bool begin(std::size_t sensor, uint32_t now_ms) = 0;
    virtual EchoPoll poll(std::size_t sensor, uint32_t now_ms, uint16_t& net_clearance_mm) = 0;
    virtual void cancel(std::size_t sensor) = 0;
};

// Sensors i and i+4 face opposite directions (FL/BR, FR/BL, RF/LB, RR/LF) and fire together; groups
// run round robin with no pulseIn/delay/spin. All eight sensors are conservatively considered
// relevant. 25 ms timeout + 5 ms quiet gap => 4 groups x 30 ms = 120 ms worst-case round at
// sufficiently frequent poll(), below the 200 ms freshness limit. HAL cancel() must be safe to call
// for a sensor whose begin() failed. Channels not fitted (SafetyConfig::installed_ranges) are skipped;
// groups with no fitted channel are skipped entirely, so fewer sensors give a faster round.
static const std::size_t kSensorGroups = kSensorCount / 2;
class UltrasonicScheduler {
public:
    UltrasonicScheduler(UltrasonicHal& hal, SafetyCore& safety);
    void poll(uint32_t now_ms);
    bool active() const { return active_; }
    std::size_t nextGroup() const { return group_; }
    static std::size_t sensorOf(std::size_t group, std::size_t member) { return group + member * kSensorGroups; }
    static const uint32_t kEchoTimeoutMs = 25;
    static const uint32_t kQuietGapMs = 5;
private:
    void complete(std::size_t member, bool valid, uint16_t clearance_mm, uint32_t now_ms);
    void finishGroup(uint32_t now_ms);
    UltrasonicHal& hal_;
    SafetyCore& safety_;
    std::size_t group_;
    bool active_;
    bool waiting_gap_;
    bool done_[2];
    uint32_t started_at_ms_;
    uint32_t finished_at_ms_;
};

// Production skeleton implementation: explicitly unavailable, never clear.
class DisabledUltrasonicHal : public UltrasonicHal {
public:
    bool begin(std::size_t, uint32_t) override { return false; }
    EchoPoll poll(std::size_t, uint32_t, uint16_t&) override { return EchoPoll::Invalid; }
    void cancel(std::size_t) override {}
};
}  // namespace robot
#endif
