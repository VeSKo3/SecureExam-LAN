#include "server.hpp"
#include <iostream>
#include <filesystem>

int main() {
    try {
        auto data_dir = std::filesystem::current_path() / "teacher-data";
        if (!std::filesystem::exists(data_dir)) data_dir = std::filesystem::current_path().parent_path() / "teacher-data";
        const std::string data_dir_string = std::filesystem::absolute(data_dir).string();
        asio::io_context io_ctx;
        secureexam::Server server(io_ctx, 8080, data_dir_string);
        std::cout << "[Server] SecureExam-LAN Protocol Stack Listening on TCP port 8080...\n"; //[cite: 1]
        io_ctx.run();
    } catch (const std::exception& e) {
        std::cerr << "Server Error: " << e.what() << "\n";
    }
    return 0;
}
