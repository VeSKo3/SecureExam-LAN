#ifndef SECUREEXAM_SCHEDULER_HPP
#define SECUREEXAM_SCHEDULER_HPP

#include <asio.hpp>
#include <functional>
#include <chrono>

namespace secureexam {

class Scheduler {
public:
    Scheduler(asio::io_context& io_ctx);
    void schedule_key_release(std::chrono::seconds delay, std::function<void()> callback);

private:
    asio::steady_timer timer_;
};

} // namespace secureexam

#endif