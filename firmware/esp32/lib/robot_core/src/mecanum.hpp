#ifndef ROBOT_MECANUM_HPP
#define ROBOT_MECANUM_HPP

#include "protocol.hpp"

namespace robot {

// Wheel order FL, FR, RL, RR (same as STATUS encoders). X-configuration rollers seen from above;
// x forward, y left, omega counter-clockwise. lever_mm = half wheelbase + half track (lx + ly).
//   FL = vx - vy - lever*w   FR = vx + vy + lever*w   RL = vx + vy - lever*w   RR = vx - vy + lever*w
struct WheelTargets {
    int16_t mm_s[kWheelCount];
    bool scaled;  // true when all four were reduced together to respect max_wheel_mm_s
    WheelTargets() : mm_s(), scaled(false) {}
};
// If any wheel would exceed max_wheel_mm_s, all four are scaled by one factor (never one clipped
// alone), so the body keeps the commanded direction and only slows down.
WheelTargets mecanumInverse(int16_t vx_mm_s, int16_t vy_mm_s, int16_t angular_mrad_s,
                            uint16_t lever_mm, uint16_t max_wheel_mm_s);

// Skid-steer (four ordinary wheels, two per side): FL = RL = vx - w*B/2, FR = RR = vx + w*B/2, with B the
// effective track (calibrated; larger than the geometric track because the tyres scrub when turning).
// Same uniform scaling as above when a wheel would exceed max_wheel_mm_s.
WheelTargets skidInverse(int16_t vx_mm_s, int16_t angular_mrad_s, uint16_t track_mm, uint16_t max_wheel_mm_s);

// Per-wheel PI with feed-forward and conditional-integration anti-windup. Output is a signed
// duty in permille. An out-of-range dt (<=0 or >100 ms, e.g. a stalled loop) resets and outputs 0.
class WheelPi {
public:
    WheelPi(float kp, float ki, float kff, int16_t output_limit_permille);
    int16_t update(float target_mm_s, float measured_mm_s, float dt_s);
    void reset();
    float integral() const { return integral_; }
private:
    float kp_;
    float ki_;
    float kff_;
    float limit_;
    float integral_;
};
}  // namespace robot
#endif
