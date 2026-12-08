#include "client.hpp"
#include <iostream>
#include <string>
#include <cstdlib>

int main() {
    try {
        asio::io_context io_ctx;
        std::string host, student_id, password;
        std::cout << "Teacher server IP: "; std::getline(std::cin, host);
        std::cout << "Student ID: "; std::getline(std::cin, student_id);
        std::cout << "Password: "; std::getline(std::cin, password);
        secureexam::Client client(io_ctx, host, 8080, student_id, password);
        client.connect();
        io_ctx.run();
    } catch (const std::exception& e) {
        std::cerr << "Client Error: " << e.what() << "\n";
    }
    return 0;
}
