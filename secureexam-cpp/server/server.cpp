#include "server.hpp"
#include <iostream>
#include <fstream>
#include <filesystem>
#include <iterator>
#include <nlohmann/json.hpp>

namespace secureexam {

Server::Server(asio::io_context& io_ctx, short port, std::string data_dir)
    : acceptor_(io_ctx, asio::ip::tcp::endpoint(asio::ip::tcp::v4(), port)),
      data_dir_(std::move(data_dir)) {
    std::ifstream students_file(std::filesystem::path(data_dir_) / "students.json");
    if (students_file) {
        nlohmann::json entries;
        students_file >> entries;
        for (const auto& item : entries) students_[item.at("student_id").get<std::string>()] = item.at("password_sha256").get<std::string>();
    }
    do_accept();
}

bool Server::authenticate(const std::string& student_id, const std::string& password_sha256) const {
    auto it = students_.find(student_id);
    return it != students_.end() && it->second == password_sha256;
}

bool Server::claim_student_session(const std::string& student_id) {
    return active_students_.insert(student_id).second;
}

std::string Server::paper_for_student(const std::string& student_id) const {
    auto path = std::filesystem::path(data_dir_) / "papers" / (student_id + ".pdf");
    std::ifstream input(path, std::ios::binary);
    if (!input) return "";
    return std::string(std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>());
}

void Server::do_accept() {
    acceptor_.async_accept([this](std::error_code ec, asio::ip::tcp::socket socket) {
        if (!ec) {
            auto session = std::make_shared<Session>(std::move(socket), *this);
            sessions_.push_back(session);
            session->start();
        }
        do_accept();
    });
}

} // namespace secureexam
