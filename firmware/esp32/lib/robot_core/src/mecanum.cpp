#include "mecanum.hpp"

namespace robot {
WheelTargets mecanumInverse(int16_t vx, int16_t vy, int16_t angular_mrad_s, uint16_t lever_mm,
                            uint16_t max_wheel_mm_s) {
    const int32_t rot = static_cast<int32_t>(angular_mrad_s) * lever_mm / 1000;
    const int32_t raw[kWheelCount] = {vx - vy - rot, vx + vy + rot, vx + vy - rot, vx - vy + rot};
    int32_t peak = 0;
    for (std::size_t i = 0; i < kWheelCount; ++i) {
        const int32_t magnitude = raw[i] < 0 ? -raw[i] : raw[i];
        if (magnitude > peak) peak = magnitude;
    }
    WheelTargets out;
    out.scaled = peak > max_wheel_mm_s;
    for (std::size_t i = 0; i < kWheelCount; ++i) {
        // Truncation toward zero keeps every wheel within the limit.
        const int32_t value = out.scaled ? raw[i] * max_wheel_mm_s / peak : raw[i];
        out.mm_s[i] = static_cast<int16_t>(value);
    }
    return out;
}

WheelTargets skidInverse(int16_t vx, int16_t angular_mrad_s, uint16_t track_mm, uint16_t max_wheel_mm_s) {
    const int32_t half = static_cast<int32_t>(angular_mrad_s) * track_mm / 2000;
    const int32_t left = vx - half, right = vx + half;
    const int32_t peak = (left < 0 ? -left : left) > (right < 0 ? -right : right) ? (left < 0 ? -left : left)
                                                                                  : (right < 0 ? -right : right);
    WheelTargets out;
    out.scaled = peak > max_wheel_mm_s;
    const int32_t l = out.scaled ? left * max_wheel_mm_s / peak : left;
    const int32_t r = out.scaled ? right * max_wheel_mm_s / peak : right;
    out.mm_s[0] = static_cast<int16_t>(l); out.mm_s[2] = static_cast<int16_t>(l);
    out.mm_s[1] = static_cast<int16_t>(r); out.mm_s[3] = static_cast<int16_t>(r);
    return out;
}

WheelPi::WheelPi(float kp, float ki, float kff, int16_t output_limit_permille)
    : kp_(kp), ki_(ki), kff_(kff),
      limit_(output_limit_permille < 0 ? 0.0f : static_cast<float>(output_limit_permille)),
      integral_(0.0f) {}

void WheelPi::reset() { integral_ = 0.0f; }

int16_t WheelPi::update(float target, float measured, float dt_s) {
    if (!(dt_s > 0.0f && dt_s <= 0.1f)) {  // also rejects NaN
        reset();
        return 0;
    }
    const float error = target - measured;
    const float base = kff_ * target + kp_ * error;
    const float candidate = integral_ + ki_ * error * dt_s;
    const float unclamped = base + candidate;
    // Integrate only while unsaturated, or when the step moves the output back toward the range.
    if ((unclamped <= limit_ && unclamped >= -limit_) ||
        (unclamped > limit_ && error < 0.0f) || (unclamped < -limit_ && error > 0.0f)) {
        integral_ = candidate;
    }
    if (integral_ > limit_) integral_ = limit_;
    if (integral_ < -limit_) integral_ = -limit_;
    float out = base + integral_;
    if (out > limit_) out = limit_;
    if (out < -limit_) out = -limit_;
    return static_cast<int16_t>(out);
}
}  // namespace robot
