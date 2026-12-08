#ifndef SECUREEXAM_STATE_HPP
#define SECUREEXAM_STATE_HPP

#include <string>

namespace secureexam {

enum class ClientState {
    CONNECTED,
    AUTHENTICATED,
    PAPER_BUFFERED,
    READY,
    KEY_RECEIVED,
    EXAM_RUNNING,
    SUBMITTED
}; //[cite: 1]

bool is_valid_transition(ClientState current, ClientState next);
std::string state_to_string(ClientState state);

} // namespace secureexam

#endif