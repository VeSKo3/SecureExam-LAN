#include "common/codec.hpp"
#include <cassert>
#include <iostream>

int main() {
    using namespace secureexam;

    Header original_header{MAGIC_BYTES, static_cast<uint8_t>(MsgType::AUTH), Flags::CLEARTEXT, 0};
    std::vector<uint8_t> payload = {'t', 'e', 's', 't'};

    auto encoded = Codec::encode(original_header, payload);
    assert(encoded.size() == 8 + payload.size());

    std::array<uint8_t, 8> header_bytes;
    std::copy(encoded.begin(), encoded.begin() + 8, header_bytes.begin());

    Header decoded_header;
    bool success = Codec::decode_header(header_bytes, decoded_header);

    assert(success);
    assert(decoded_header.magic == MAGIC_BYTES);
    assert(decoded_header.msg_type == static_cast<uint8_t>(MsgType::AUTH));
    assert(decoded_header.payload_len == payload.size());

    std::cout << "[TEST PASSED] Codec Header Roundtrip\n";
    return 0;
}