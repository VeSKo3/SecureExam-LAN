#ifndef SECUREEXAM_CLIENT_HPP
#define SECUREEXAM_CLIENT_HPP

#include "common/frame.hpp"
#include "common/crypto.hpp"
#include <asio.hpp>
#include <array>
#include <vector>
#include <string>
#include <deque>

namespace secureexam {

class Client {
public:
    Client(asio::io_context& io_ctx, const std::string& host, short port, std::string student_id, std::string password);
    void connect();

private:
    void read_header();
    void read_payload(Header header);
    void process_message(Header header, const std::vector<uint8_t>& payload);
    void send_frame(MsgType type, uint8_t flags, const std::vector<uint8_t>& payload);
    void write_next();

    asio::ip::tcp::socket socket_;
    asio::ip::tcp::endpoint endpoint_;
    std::string student_id_;
    std::string password_;
    bool logged_in_{false};
    std::array<uint8_t, 8> header_buffer_;
    std::vector<uint8_t> payload_buffer_;
    
    AesGcmCiphertext buffered_paper_; // Saved in memory prior to exam start[cite: 1]
    std::deque<std::vector<uint8_t>> write_queue_;
    bool write_in_progress_{false};
};

} // namespace secureexam

#endif
