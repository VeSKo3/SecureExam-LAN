#include "session.hpp"
#include "server.hpp"
#include "common/codec.hpp"
#include "common/messages.hpp"
#include "common/crypto.hpp"
#include <nlohmann/json.hpp>
#include <iostream>
#include <stdexcept>
#include <iomanip>
#include <sstream>

namespace secureexam {

Session::Session(asio::ip::tcp::socket socket, Server& server)
    : socket_(std::move(socket)), server_(server) {}

void Session::start() {
    read_header();
}

void Session::read_header() {
    auto self(shared_from_this());
    asio::async_read(socket_, asio::buffer(header_buffer_),
        [this, self](std::error_code ec, std::size_t) {
            if (!ec) {
                Header header;
                if (Codec::decode_header(header_buffer_, header)) {
                    if (header.payload_len > 16 * 1024 * 1024) { socket_.close(); return; }
                    read_payload(header);
                } else {
                    std::cerr << "[Server] Invalid magic bytes received. Closing socket.\n"; //[cite: 1]
                }
            }
        });
}

void Session::read_payload(Header header) {
    auto self(shared_from_this());
    payload_buffer_.resize(header.payload_len);
    asio::async_read(socket_, asio::buffer(payload_buffer_),
        [this, self, header](std::error_code ec, std::size_t) {
            if (!ec) {
                process_message(header, payload_buffer_);
                read_header();
            }
        });
}

void Session::process_message(const Header& header, const std::vector<uint8_t>& payload) {
    MsgType type = static_cast<MsgType>(header.msg_type);

    if (type == MsgType::HELLO && state_ == ClientState::CONNECTED) {
        const std::string hello = R"({"protocol":"SecureExam-LAN","version":1})";
        send_frame(MsgType::HELLO, Flags::CLEARTEXT, std::vector<uint8_t>(hello.begin(), hello.end()));
        return;
    }
    
    if (type == MsgType::AUTH) {
        if (state_ != ClientState::CONNECTED) return;
        auto auth = nlohmann::json::parse(payload.begin(), payload.end()).get<AuthPayload>();
        if (!server_.authenticate(auth.student_id, auth.password_sha256)) {
            auto denied = nlohmann::json(LoginResultPayload{false, "Invalid student ID or password"}).dump();
            send_frame(MsgType::AUTH, Flags::CLEARTEXT, std::vector<uint8_t>(denied.begin(), denied.end()));
            close_after_writes_ = true;
            return;
        }
        student_id_ = auth.student_id;
        const auto paper = server_.paper_for_student(student_id_);
        if (paper.empty() || !server_.claim_student_session(student_id_)) {
            auto denied = nlohmann::json(LoginResultPayload{false, "No paper assigned or this student is already logged in"}).dump();
            send_frame(MsgType::AUTH, Flags::CLEARTEXT, std::vector<uint8_t>(denied.begin(), denied.end()));
            close_after_writes_ = true;
            return;
        }
        state_ = ClientState::AUTHENTICATED;
        std::cout << "[Server] Authenticated student: " << student_id_ << "\n";
        auto accepted = nlohmann::json(LoginResultPayload{true, "Login accepted"}).dump();
        send_frame(MsgType::AUTH, Flags::CLEARTEXT, std::vector<uint8_t>(accepted.begin(), accepted.end()));
        paper_key_ = Crypto::random_aes_128_key();
        const std::vector<uint8_t> plain_pdf(paper.begin(), paper.end());
        const auto encrypted = Crypto::encrypt_aes_gcm(plain_pdf, paper_key_);
        std::vector<uint8_t> encrypted_payload;
        encrypted_payload.reserve(encrypted.iv.size() + encrypted.tag.size() + encrypted.ciphertext.size());
        encrypted_payload.insert(encrypted_payload.end(), encrypted.iv.begin(), encrypted.iv.end());
        encrypted_payload.insert(encrypted_payload.end(), encrypted.tag.begin(), encrypted.tag.end());
        encrypted_payload.insert(encrypted_payload.end(), encrypted.ciphertext.begin(), encrypted.ciphertext.end());
        buffered_paper_hash_ = Crypto::sha256(encrypted_payload);
        send_frame(MsgType::PAPER, Flags::ENCRYPTED, encrypted_payload);
        state_ = ClientState::PAPER_BUFFERED;
    } 
    else if (type == MsgType::PAPER_ACK) {
        if (state_ != ClientState::PAPER_BUFFERED || header.flags != Flags::CLEARTEXT) return;
        auto ack = nlohmann::json::parse(payload.begin(), payload.end()).get<PaperAckPayload>();
        if (ack.student_id != student_id_ || ack.paper_hash != buffered_paper_hash_) {
            socket_.close();
            return;
        }
        std::cout << "[Server] Paper buffered and SHA-256 hash verified for: " << student_id_ << "\n";
        state_ = ClientState::READY;
        std::ostringstream key_hex;
        for (uint8_t byte : paper_key_) key_hex << std::hex << std::setw(2) << std::setfill('0') << static_cast<int>(byte);
        auto key_release = nlohmann::json(KeyReleasePayload{key_hex.str()}).dump();
        send_frame(MsgType::KEY_RELEASE, Flags::CLEARTEXT, std::vector<uint8_t>(key_release.begin(), key_release.end()));
        auto ready = nlohmann::json(LoginResultPayload{true, "READY"}).dump();
        send_frame(MsgType::READY, Flags::CLEARTEXT, std::vector<uint8_t>(ready.begin(), ready.end()));
    } 
        else if (type == MsgType::SUBMIT) {
        if (state_ != ClientState::READY) return;
        auto submit = nlohmann::json::parse(payload.begin(), payload.end()).get<SubmitPayload>();
        if (submit.student_id != student_id_) { socket_.close(); return; }
        state_ = ClientState::SUBMITTED;
        std::cout << "[Server] Received exam submission from: " << student_id_ << "\n";
        send_frame(MsgType::SUBMIT_ACK, Flags::CLEARTEXT, {});
    }
}

void Session::send_frame(MsgType type, uint8_t flags, const std::vector<uint8_t>& payload) {
    Header header{MAGIC_BYTES, static_cast<uint8_t>(type), flags, 0};
    write_queue_.push_back(Codec::encode(header, payload));
    if (!write_in_progress_) write_next();
}

void Session::write_next() {
    if (write_queue_.empty() || !socket_.is_open()) {
        write_in_progress_ = false;
        if (close_after_writes_ && socket_.is_open()) socket_.close();
        return;
    }
    write_in_progress_ = true;
    auto self = shared_from_this();
    asio::async_write(socket_, asio::buffer(write_queue_.front()), [this, self](std::error_code ec, std::size_t) {
        if (ec) { write_queue_.clear(); write_in_progress_ = false; return; }
        write_queue_.pop_front();
        write_next();
    });
}

} // namespace secureexam

