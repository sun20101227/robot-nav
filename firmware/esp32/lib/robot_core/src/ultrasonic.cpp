#include "ultrasonic.hpp"

namespace robot {
UltrasonicScheduler::UltrasonicScheduler(UltrasonicHal& hal, SafetyCore& safety)
    : hal_(hal), safety_(safety), group_(0), active_(false), waiting_gap_(false), done_(),
      started_at_ms_(0), finished_at_ms_(0) {}

void UltrasonicScheduler::complete(std::size_t member, bool valid, uint16_t clearance_mm, uint32_t now_ms) {
    const std::size_t sensor = sensorOf(group_, member);
    ClearanceReading reading;
    reading.valid = valid;
    reading.clearance_mm = valid ? clearance_mm : 0;
    // Use trigger time conservatively, not processing time, so a delayed poll
    // cannot fabricate freshness for an old captured echo.
    reading.measured_at_ms = started_at_ms_;
    safety_.updateClearance(sensor, reading, now_ms);
    hal_.cancel(sensor);
    done_[member] = true;
}
void UltrasonicScheduler::finishGroup(uint32_t now_ms) {
    active_ = false;
    waiting_gap_ = true;
    finished_at_ms_ = now_ms;
    group_ = (group_ + 1) % kSensorGroups;
    safety_.tick(now_ms);
}
void UltrasonicScheduler::poll(uint32_t now_ms) {
    safety_.tick(now_ms);
    if (active_) {
        // At the timeout boundary, a late HAL result must not count as valid.
        const bool expired = elapsedMs(now_ms, started_at_ms_) >= kEchoTimeoutMs;
        for (std::size_t member = 0; member < 2; ++member) {
            if (done_[member]) continue;
            if (expired) { complete(member, false, 0, now_ms); continue; }
            uint16_t clearance = 0;
            const EchoPoll state = hal_.poll(sensorOf(group_, member), now_ms, clearance);
            if (state == EchoPoll::ValidClearance) complete(member, true, clearance, now_ms);
            else if (state != EchoPoll::Pending) complete(member, false, 0, now_ms);
        }
        if (done_[0] && done_[1]) finishGroup(now_ms);
        return;
    }
    if (waiting_gap_ &&
        (elapsedMs(now_ms, finished_at_ms_) < kQuietGapMs ||
         elapsedMs(now_ms, started_at_ms_) < kEchoTimeoutMs + kQuietGapMs)) return;
    // Skip groups with no fitted sensor (bounded: at most one full pass).
    for (std::size_t tries = 0; tries < kSensorGroups && !safety_.installed(sensorOf(group_, 0)) &&
                                !safety_.installed(sensorOf(group_, 1)); ++tries)
        group_ = (group_ + 1) % kSensorGroups;
    if (!safety_.installed(sensorOf(group_, 0)) && !safety_.installed(sensorOf(group_, 1))) return;
    waiting_gap_ = false;
    started_at_ms_ = now_ms;
    active_ = true;
    for (std::size_t member = 0; member < 2; ++member) {
        // A channel that is not fitted is neither fired nor reported.
        done_[member] = !safety_.installed(sensorOf(group_, member));
        if (!done_[member] && !hal_.begin(sensorOf(group_, member), now_ms)) complete(member, false, 0, now_ms);
    }
    if (done_[0] && done_[1]) finishGroup(now_ms);
}
}  // namespace robot
