#ifndef SECUREEXAM_CODEC_HPP
#define SECUREEXAM_CODEC_HPP

#include "common/frame.hpp"
#include <vector>
#include <cstdint>

namespace secureexam {

class Codec {
public:
    static std::vector<uint8_t> encode(Header header, const std::vector<uint8_t>& payload);
    static bool decode_header(const std::array<uint8_t, 8>& raw_bytes, Header& out_header);
};

} // namespace secureexam

#endif