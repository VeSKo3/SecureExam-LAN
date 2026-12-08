#ifndef SECUREEXAM_FRAME_HPP
#define SECUREEXAM_FRAME_HPP

#include <cstdint>
#include <array>
#include <vector>

namespace secureexam {

constexpr std::array<uint8_t, 2> MAGIC_BYTES = {'E', 'X'}; //[cite: 1]

enum class MsgType : uint8_t {
    HELLO = 0x01,
    AUTH = 0x02,
    PAPER = 0x03,
    PAPER_ACK = 0x04,
    READY = 0x05,
    KEY_RELEASE = 0x06,
    SUBMIT = 0x07,
    SUBMIT_ACK = 0x08
};

namespace Flags {
    constexpr uint8_t CLEARTEXT = 0x00; //[cite: 1]
    constexpr uint8_t ENCRYPTED = 0x01; //[cite: 1]
}

#pragma pack(push, 1)
struct Header {
    std::array<uint8_t, 2> magic;
    uint8_t msg_type;
    uint8_t flags;
    uint32_t payload_len;
};
#pragma pack(pop)

static_assert(sizeof(Header) == 8, "Header structure must be exactly 8 bytes"); //[cite: 1]

} // namespace secureexam

#endif
