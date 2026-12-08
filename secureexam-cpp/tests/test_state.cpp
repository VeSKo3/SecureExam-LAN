#include "common/state.hpp"
#include <cassert>
#include <iostream>

int main() {
    using namespace secureexam;

    // Valid transitions
    assert(is_valid_transition(ClientState::CONNECTED, ClientState::AUTHENTICATED));
    assert(is_valid_transition(ClientState::AUTHENTICATED, ClientState::PAPER_BUFFERED));
    assert(is_valid_transition(ClientState::PAPER_BUFFERED, ClientState::READY));

    // Invalid transitions (illegal skips)
    assert(!is_valid_transition(ClientState::CONNECTED, ClientState::READY));
    assert(!is_valid_transition(ClientState::CONNECTED, ClientState::EXAM_RUNNING));
    assert(!is_valid_transition(ClientState::SUBMITTED, ClientState::AUTHENTICATED));

    std::cout << "[TEST PASSED] Client Lifecycle State Machine Verification\n"; //[cite: 1]
    return 0;
}