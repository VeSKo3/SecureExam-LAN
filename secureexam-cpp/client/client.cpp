#include "client.hpp"
#include "common/codec.hpp"
#include "common/messages.hpp"
#include <iostream>
#include <nlohmann/json.hpp>
#include <fstream>
#include <filesystem>
#include <iomanip>
#include <sstream>

namespace secureexam {

Client::Client(asio::io_context& io_ctx, const std::string& host, short port, std::string student_id, std::string password)
    : socket_(io_ctx),
      endpoint_(asio::ip::make_address(host), port),
      student_id_(std::move(student_id)), password_(std::move(password)) {}

void Client::connect() {
    socket_.async_connect(endpoint_, [this](std::error_code ec) {
        if (!ec) {
            std::cout << "[Client] Connected to exam server. Starting EX protocol handshake...\n";
            const std::string hello = R"({"client":"secureexam-cpp"})";
            send_frame(MsgType::HELLO, Flags::CLEARTEXT, std::vector<uint8_t>(hello.begin(), hello.end()));
            read_header();
        }
    });
}

void Client::read_header() {
    asio::async_read(socket_, asio::buffer(header_buffer_),
        [this](std::error_code ec, std::size_t) {
            if (!ec) {
                Header header;
                if (Codec::decode_header(header_buffer_, header)) {
                    read_payload(header);
                }
            }
        });
}

void Client::read_payload(Header header) {
    payload_buffer_.resize(header.payload_len);
    asio::async_read(socket_, asio::buffer(payload_buffer_),
        [this, header](std::error_code ec, std::size_t) {
            if (!ec) {
                process_message(header, payload_buffer_);
                read_header();
            }
        });
}

void Client::process_message(Header header, const std::vector<uint8_t>& payload) {
    MsgType type = static_cast<MsgType>(header.msg_type);

    if (type == MsgType::HELLO) {
        std::cout << "[Client] EX protocol recognized. Sending authentication...\n";
        AuthPayload auth{student_id_, Crypto::sha256_string(password_)};
        auto auth_json = nlohmann::json(auth).dump();
        send_frame(MsgType::AUTH, Flags::CLEARTEXT, std::vector<uint8_t>(auth_json.begin(), auth_json.end()));
    }
    else if (type == MsgType::AUTH) {
        auto result = nlohmann::json::parse(payload.begin(), payload.end()).get<LoginResultPayload>();
        if (!result.accepted) {
            std::cout << "Login failed: " << result.message << "\n";
            socket_.close();
            return;
        }
        logged_in_ = true;
        std::cout << "Login successful. You cannot log out until the teacher ends the session.\n";
    }
    else if (type == MsgType::PAPER) {
        if (header.flags != Flags::ENCRYPTED || payload.size() < 28) {
            std::cerr << "Invalid encrypted PDF frame.\n";
            socket_.close();
            return;
        }
        buffered_paper_.iv.assign(payload.begin(), payload.begin() + 12);
        buffered_paper_.tag.assign(payload.begin() + 12, payload.begin() + 28);
        buffered_paper_.ciphertext.assign(payload.begin() + 28, payload.end());
        const auto digest = Crypto::sha256(payload);
        PaperAckPayload ack{student_id_, digest};
        std::string json_str = nlohmann::json(ack).dump();
        std::vector<uint8_t> bytes(json_str.begin(), json_str.end());
        
        send_frame(MsgType::PAPER_ACK, Flags::CLEARTEXT, bytes);
        std::cout << "[Client] Encrypted PDF buffered; PAPER_ACK sent.\n";
    }
    else if (type == MsgType::KEY_RELEASE) {
        auto release = nlohmann::json::parse(payload.begin(), payload.end()).get<KeyReleasePayload>();
        std::vector<uint8_t> key;
        for (size_t i = 0; i + 1 < release.hex_key.size(); i += 2) {
            key.push_back(static_cast<uint8_t>(std::stoul(release.hex_key.substr(i, 2), nullptr, 16)));
        }
        std::vector<uint8_t> pdf;
        if (!Crypto::decrypt_aes_gcm(buffered_paper_, key, pdf) || pdf.size() < 5 || std::string(pdf.begin(), pdf.begin() + 5) != "%PDF-") {
            std::cerr << "PDF decryption or authentication failed.\n";
            socket_.close();
            return;
        }
        auto path = std::filesystem::temp_directory_path() / ("SecureExam_" + student_id_ + ".pdf");
        std::ofstream out(path, std::ios::binary);
        out.write(reinterpret_cast<const char*>(pdf.data()), static_cast<std::streamsize>(pdf.size()));
        std::cout << "Decrypted question paper saved to: " << path.string() << "\n";
    }
    else if (type == MsgType::READY) {
        std::cout << "Session is active. Leave this client open; there is no student logout. "
                     "The teacher ends the session by stopping the server.\n";
    }
    else if (type == MsgType::SUBMIT_ACK) {
        std::cout << "[Client] Exam submission confirmed by server. Exiting.\n";
        socket_.close();
    }
    else if (type == MsgType::PAPER_ACK) {
        std::cout << "Paper hash accepted; session ready.\n";
    }
}

void Client::send_frame(MsgType type, uint8_t flags, const std::vector<uint8_t>& payload) {
    Header header{MAGIC_BYTES, static_cast<uint8_t>(type), flags, 0};
    write_queue_.push_back(Codec::encode(header, payload));
    if (!write_in_progress_) write_next();
}

void Client::write_next() {
    if (write_queue_.empty() || !socket_.is_open()) { write_in_progress_ = false; return; }
    write_in_progress_ = true;
    asio::async_write(socket_, asio::buffer(write_queue_.front()), [this](std::error_code ec, std::size_t) {
        if (ec) { write_queue_.clear(); write_in_progress_ = false; return; }
        write_queue_.pop_front();
        write_next();
    });
}

} // namespace secureexam
