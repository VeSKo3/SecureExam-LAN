#include "common/codec.hpp"
#include <asio.hpp>
#include <cstring>

namespace secureexam {

std::vector<uint8_t> Codec::encode(Header header, const std::vector<uint8_t>& payload) {
    header.payload_len = asio::detail::socket_ops::host_to_network_long(static_cast<uint32_t>(payload.size()));
    
    std::vector<uint8_t> buffer(sizeof(Header) + payload.size());
    std::memcpy(buffer.data(), &header, sizeof(Header));
    if (!payload.empty()) {
        std::memcpy(buffer.data() + sizeof(Header), payload.data(), payload.size());
    }
    return buffer;
}

bool Codec::decode_header(const std::array<uint8_t, 8>& raw_bytes, Header& out_header) {
    std::memcpy(&out_header, raw_bytes.data(), sizeof(Header));
    if (out_header.magic != MAGIC_BYTES) {
        return false; // Reject non-matching protocol bytes ('EX')[cite: 1]
    }
    out_header.payload_len = asio::detail::socket_ops::network_to_host_long(out_header.payload_len);
    return true;
}

} // namespace secureexam