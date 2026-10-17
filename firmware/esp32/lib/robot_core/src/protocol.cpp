#include "protocol.hpp"

namespace robot {
namespace {
uint16_t readU16(const uint8_t* p) {
    return static_cast<uint16_t>(static_cast<uint16_t>(p[0]) |
                                 (static_cast<uint16_t>(p[1]) << 8));
}
uint32_t readU32(const uint8_t* p) {
    return static_cast<uint32_t>(p[0]) | (static_cast<uint32_t>(p[1]) << 8) |
           (static_cast<uint32_t>(p[2]) << 16) | (static_cast<uint32_t>(p[3]) << 24);
}
void writeU16(uint8_t* p, uint16_t v) {
    p[0] = static_cast<uint8_t>(v); p[1] = static_cast<uint8_t>(v >> 8);
}
void writeU32(uint8_t* p, uint32_t v) {
    for (unsigned i = 0; i < 4; ++i) p[i] = static_cast<uint8_t>(v >> (8 * i));
}
bool supportedHeader(const uint8_t* p) {
    if (p[2] != kProtocolVersion) return false;
    const uint16_t length = readU16(p + 4);
    if (p[3] == 1 || p[3] == 2 || p[3] == 5 || p[3] == 6) return length == 0;
    if (p[3] == 3) return length == kVelocityPayload;
    return false;  // STATUS (4) is MCU->host only and is never parsed as a command.
}

bool inRange(int16_t value, int16_t limit) { return value >= -limit && value <= limit; }
}  // namespace

Frame::Frame() : version(kProtocolVersion), type(MessageType::Stop), payload_length(0),
                 sequence(0), session(0), payload() {}
StatusReport::StatusReport() : state(StatusLocked), flags(0), faults(0), clearance_mm(), valid_mask(0),
                               bumper_mask(0), encoder(), mcu_ms(0), pitch_mrad(0), roll_mrad(0), yaw_rate_mrad_s(0) {}

int16_t readI16LE(const uint8_t* bytes) {
    const uint16_t u = readU16(bytes);
    const int32_t value = u <= 32767u ? static_cast<int32_t>(u)
                                    : static_cast<int32_t>(u) - 65536;
    return static_cast<int16_t>(value);
}
void writeI16LE(uint8_t* bytes, int16_t value) {
    writeU16(bytes, static_cast<uint16_t>(value));
}
uint16_t crc16CcittFalse(const uint8_t* data, std::size_t size) {
    uint16_t crc = 0xffffu;
    for (std::size_t i = 0; i < size; ++i) {
        crc = static_cast<uint16_t>(crc ^ (static_cast<uint16_t>(data[i]) << 8));
        for (unsigned bit = 0; bit < 8; ++bit) {
            crc = static_cast<uint16_t>((crc & 0x8000u) ? (crc << 1) ^ 0x1021u : crc << 1);
        }
    }
    return crc;
}
bool validCommandFrame(const Frame& frame) {
    if (frame.version != kProtocolVersion || frame.payload_length > kMaxPayload || frame.session == 0)
        return false;
    switch (frame.type) {
    case MessageType::Stop:
    case MessageType::ArmRequest:
    case MessageType::ClearRequest:
    case MessageType::StartRequest:
        return frame.payload_length == 0;
    case MessageType::Velocity:
        if (frame.payload_length != kVelocityPayload) return false;
        return inRange(readI16LE(frame.payload), kMaxAxisMmS) &&
               inRange(readI16LE(frame.payload + 2), kMaxAxisMmS) &&
               inRange(readI16LE(frame.payload + 4), kMaxAngularMradS);
    default:
        return false;
    }
}
bool decodeFrame(const uint8_t* bytes, std::size_t size, Frame& frame) {
    if (!bytes || size < kHeaderSize + 2 || size > kMaxFrameSize) return false;
    if (bytes[0] != 0xa5 || bytes[1] != 0x5a || !supportedHeader(bytes)) return false;
    const uint16_t length = readU16(bytes + 4);
    if (length > kMaxPayload || size != kHeaderSize + length + 2) return false;
    if (crc16CcittFalse(bytes + 2, 12 + length) != readU16(bytes + 14 + length)) return false;
    Frame candidate;
    candidate.version = bytes[2];
    candidate.type = static_cast<MessageType>(bytes[3]);
    candidate.payload_length = length;
    candidate.sequence = readU32(bytes + 6);
    candidate.session = readU32(bytes + 10);
    for (std::size_t i = 0; i < length; ++i) candidate.payload[i] = bytes[14 + i];
    if (!validCommandFrame(candidate)) return false;
    frame = candidate;
    return true;
}
std::size_t encodeFrame(const Frame& frame, uint8_t* bytes, std::size_t capacity) {
    if (!bytes || !validCommandFrame(frame)) return 0;
    const std::size_t size = kHeaderSize + frame.payload_length + 2;
    if (capacity < size) return 0;
    bytes[0] = 0xa5; bytes[1] = 0x5a; bytes[2] = frame.version;
    bytes[3] = static_cast<uint8_t>(frame.type);
    writeU16(bytes + 4, frame.payload_length);
    writeU32(bytes + 6, frame.sequence); writeU32(bytes + 10, frame.session);
    for (std::size_t i = 0; i < frame.payload_length; ++i) bytes[14 + i] = frame.payload[i];
    writeU16(bytes + 14 + frame.payload_length, crc16CcittFalse(bytes + 2, 12 + frame.payload_length));
    return size;
}

std::size_t encodeStatus(const StatusReport& r, uint32_t sequence, uint32_t session,
                         uint8_t* bytes, std::size_t capacity) {
    const std::size_t size = kHeaderSize + kStatusPayload + 2;
    if (!bytes || session == 0 || capacity < size) return 0;
    bytes[0] = 0xa5; bytes[1] = 0x5a; bytes[2] = kProtocolVersion;
    bytes[3] = static_cast<uint8_t>(MessageType::Status);
    writeU16(bytes + 4, static_cast<uint16_t>(kStatusPayload));
    writeU32(bytes + 6, sequence); writeU32(bytes + 10, session);
    uint8_t* p = bytes + kHeaderSize;
    p[0] = r.state; p[1] = r.flags; writeU16(p + 2, r.faults);
    for (std::size_t i = 0; i < kStatusClearances; ++i) writeU16(p + 4 + 2 * i, r.clearance_mm[i]);
    p[20] = r.valid_mask;
    p[21] = r.bumper_mask;
    for (std::size_t i = 0; i < kWheelCount; ++i) writeU32(p + 22 + 4 * i, static_cast<uint32_t>(r.encoder[i]));
    writeU32(p + 38, r.mcu_ms);
    writeI16LE(p + 42, r.pitch_mrad);
    writeI16LE(p + 44, r.roll_mrad);
    writeI16LE(p + 46, r.yaw_rate_mrad_s);
    writeU16(bytes + kHeaderSize + kStatusPayload, crc16CcittFalse(bytes + 2, 12 + kStatusPayload));
    return size;
}

StreamParser::StreamParser() : buffer_(), used_(0), fault_(false) {}
void StreamParser::reset() { used_ = 0; fault_ = false; }
bool StreamParser::takeFault() {
    const bool fault = fault_;
    fault_ = false;
    return fault;
}
std::size_t StreamParser::bufferedBytes() const { return used_; }
void StreamParser::discard(std::size_t count) {
    if (count >= used_) { used_ = 0; return; }
    for (std::size_t i = count; i < used_; ++i) buffer_[i - count] = buffer_[i];
    used_ -= count;
}
bool StreamParser::push(uint8_t byte, Frame& frame) {
    if (used_ == kMaxFrameSize) {
        fault_ = true;
        discard(1);
    }
    buffer_[used_++] = byte;
    std::size_t first_incomplete = used_;
    for (std::size_t pos = 0; pos < used_; ++pos) {
        if (buffer_[pos] != 0xa5) continue;
        const std::size_t remaining = used_ - pos;
        if (remaining == 1) {
            if (first_incomplete == used_) first_incomplete = pos;
            continue;
        }
        if (buffer_[pos + 1] != 0x5a) continue;
        if (remaining < 6) {
            if (first_incomplete == used_) first_incomplete = pos;
            continue;
        }
        const uint16_t length = readU16(buffer_ + pos + 4);
        if (length > kMaxPayload || !supportedHeader(buffer_ + pos)) {
            if (first_incomplete == used_) fault_ = true;
            continue;
        }
        const std::size_t size = kHeaderSize + length + 2;
        if (remaining < size) {
            if (first_incomplete == used_) first_incomplete = pos;
            continue;
        }
        if (decodeFrame(buffer_ + pos, size, frame)) {
            if (pos != 0) fault_ = true;
            discard(pos + size);
            return true;
        }
        fault_ = true;
    }
    if (first_incomplete != 0) fault_ = true;
    discard(first_incomplete);
    return false;
}
}  // namespace robot
