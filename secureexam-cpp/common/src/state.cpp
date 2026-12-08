#include "common/state.hpp"

namespace secureexam {

bool is_valid_transition(ClientState current, ClientState next) {
    switch (current) {
        case ClientState::CONNECTED:
            return next == ClientState::AUTHENTICATED;
        case ClientState::AUTHENTICATED:
            return next == ClientState::PAPER_BUFFERED;
        case ClientState::PAPER_BUFFERED:
            return next == ClientState::READY;
        case ClientState::READY:
            return next == ClientState::KEY_RECEIVED;
        case ClientState::KEY_RECEIVED:
            return next == ClientState::EXAM_RUNNING;
        case ClientState::EXAM_RUNNING:
            return next == ClientState::SUBMITTED;
        case ClientState::SUBMITTED:
            return false;
    } //[cite: 1]
    return false;
}

std::string state_to_string(ClientState state) {
    switch (state) {
        case ClientState::CONNECTED: return "CONNECTED";
        case ClientState::AUTHENTICATED: return "AUTHENTICATED";
        case ClientState::PAPER_BUFFERED: return "PAPER_BUFFERED";
        case ClientState::READY: return "READY";
        case ClientState::KEY_RECEIVED: return "KEY_RECEIVED";
        case ClientState::EXAM_RUNNING: return "EXAM_RUNNING";
        case ClientState::SUBMITTED: return "SUBMITTED";
    }
    return "UNKNOWN";
}

} // namespace secureexam