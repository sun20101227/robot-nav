#ifndef ROBOT_PROTOCOL_HPP
#define ROBOT_PROTOCOL_HPP

#include <cstddef>
#include <cstdint>

namespace robot {

static const std::size_t kHeaderSize = 14;
static const uint8_t kProtocolVersion = 2;
static const std::size_t kMaxPayload = 48;
static const std::size_t kMaxFrameSize = kHeaderSize + kMaxPayload + 2;

// v2 (docs/protocol-v2.md, four mecanum wheels): VELOCITY carries vx, vy (mm/s, each -150..150) and
// omega (mrad/s, -300..300) about the body centre. STATUS is MCU->host only (never accepted as a
// command); CLEAR/START are host requests the SafetyCore accepts only when the remote-start key,
// wireless e-stop receiver and a fresh zero command allow. v1/v1.1 (two-wheel) frames are rejected.
enum class MessageType : uint8_t { Stop = 1, ArmRequest = 2, Velocity = 3, Status = 4, ClearRequest = 5, StartRequest = 6 };
static const std::size_t kVelocityPayload = 6;
static const int16_t kMaxAxisMmS = 150;
static const int16_t kMaxAngularMradS = 300;
static const std::size_t kStatusPayload = 48;
static const std::size_t kStatusClearances = 8;  // FL, FR, RF, RR, BR, BL, LB, LF
static const std::size_t kWheelCount = 4;        // FL, FR, RL, RR
enum StatusState : uint8_t { StatusLocked = 0, StatusIdle = 1, StatusArmed = 2, StatusRunning = 3 };
enum StatusFlag : uint8_t {
    FlagRemoteStartKey = 1u << 0, FlagEstopReceiverOnline = 1u << 1, FlagEstopReleased = 1u << 2,
    FlagDriveFault = 1u << 3, FlagHalReady = 1u << 4, FlagImuValid = 1u << 5
};
struct StatusReport {
    uint8_t state;
    uint8_t flags;
    uint16_t faults;
    uint16_t clearance_mm[kStatusClearances];
    uint8_t valid_mask;
    uint8_t bumper_mask;
    int32_t encoder[kWheelCount];
    uint32_t mcu_ms;
    int16_t pitch_mrad;       // nose up positive
    int16_t roll_mrad;        // left side up positive
    int16_t yaw_rate_mrad_s;  // counter-clockwise positive
    StatusReport();
};

struct Frame {
    uint8_t version;
    MessageType type;
    uint16_t payload_length;
    uint32_t sequence;
    uint32_t session;
    uint8_t payload[kMaxPayload];
    Frame();
};

uint16_t crc16CcittFalse(const uint8_t* data, std::size_t size);
bool validCommandFrame(const Frame& frame);
bool decodeFrame(const uint8_t* bytes, std::size_t size, Frame& frame);
// Returns 0 for invalid arguments, unsupported STATUS, or insufficient capacity.
std::size_t encodeFrame(const Frame& frame, uint8_t* bytes, std::size_t capacity);
// MCU->host STATUS (16 + 42 bytes). Returns 0 for a zero session or insufficient capacity.
std::size_t encodeStatus(const StatusReport& report, uint32_t sequence, uint32_t session,
                         uint8_t* bytes, std::size_t capacity);
int16_t readI16LE(const uint8_t* bytes);
void writeI16LE(uint8_t* bytes, int16_t value);

// Fixed 64-byte buffer, no heap, no unbounded loops. Each call yields at most one
// verified command. A corrupt prefix is scanned byte-wise; a later complete,
// CRC-valid frame can supersede an incomplete corrupt candidate.
class StreamParser {
public:
    StreamParser();
    void reset();
    bool push(uint8_t byte, Frame& frame);
    std::size_t bufferedBytes() const;
    bool takeFault();
private:
    void discard(std::size_t count);
    uint8_t buffer_[kMaxFrameSize];
    std::size_t used_;
    bool fault_;
};

}  // namespace robot
#endif
