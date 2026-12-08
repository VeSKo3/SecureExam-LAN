#ifndef SECUREEXAM_SESSION_HPP
#define SECUREEXAM_SESSION_HPP

#include "common/frame.hpp"
#include "common/state.hpp"
#include <asio.hpp>
#include <memory>
#include <array>
#include <vector>
#include <string>
#include <deque>

namespace secureexam {
class Server;

class Session : public std::enable_shared_from_this<Session> {
public:
    Session(asio::ip::tcp::socket socket, Server& server);
    void start();
    void send_frame(MsgType type, uint8_t flags, const std::vector<uint8_t>& payload);
    ClientState get_state() const { return state_; }
    std::string get_student_id() const { return student_id_; }

private:
    void read_header();
    void read_payload(Header header);
    void process_message(const Header& header, const std::vector<uint8_t>& payload);
    void write_next();

    asio::ip::tcp::socket socket_;
    Server& server_;
    ClientState state_{ClientState::CONNECTED};
    std::string student_id_;
    std::array<uint8_t, 8> header_buffer_{};
    std::vector<uint8_t> payload_buffer_;
    std::vector<uint8_t> paper_key_;
    std::string buffered_paper_hash_;
    std::deque<std::vector<uint8_t>> write_queue_;
    bool write_in_progress_{false};
    bool close_after_writes_{false};
};
} // namespace secureexam

#endif
