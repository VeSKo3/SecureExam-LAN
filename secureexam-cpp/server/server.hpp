#ifndef SECUREEXAM_SERVER_HPP
#define SECUREEXAM_SERVER_HPP

#include "session.hpp"
#include <asio.hpp>
#include <vector>
#include <memory>
#include <string>
#include <unordered_map>
#include <unordered_set>

namespace secureexam {

class Server {
public:
    Server(asio::io_context& io_ctx, short port, std::string data_dir);
    bool authenticate(const std::string& student_id, const std::string& password_sha256) const;
    bool claim_student_session(const std::string& student_id);
    std::string paper_for_student(const std::string& student_id) const;

private:
    void do_accept();

    asio::ip::tcp::acceptor acceptor_;
    std::vector<std::shared_ptr<Session>> sessions_;
    std::string data_dir_;
    std::unordered_map<std::string, std::string> students_;
    std::unordered_set<std::string> active_students_;
};

} // namespace secureexam

#endif
