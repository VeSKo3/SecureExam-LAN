#include "scheduler.hpp"

namespace secureexam {

Scheduler::Scheduler(asio::io_context& io_ctx) : timer_(io_ctx) {}

void Scheduler::schedule_key_release(std::chrono::seconds delay, std::function<void()> callback) {
    timer_.expires_after(delay);
    timer_.async_wait([callback](const std::error_code& ec) {
        if (!ec) {
            callback(); // Microsecond-synchronized exam start broadcast[cite: 1]
        }
    });
}

} // namespace secureexam