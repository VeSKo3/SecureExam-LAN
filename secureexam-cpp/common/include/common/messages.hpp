#ifndef SECUREEXAM_MESSAGES_HPP
#define SECUREEXAM_MESSAGES_HPP

#include <string>
#include <vector>
#include <nlohmann/json.hpp>

namespace secureexam {

struct AuthPayload {
    std::string student_id;
    std::string password_sha256;
    NLOHMANN_DEFINE_TYPE_INTRUSIVE(AuthPayload, student_id, password_sha256)
};

struct LoginResultPayload {
    bool accepted;
    std::string message;
    NLOHMANN_DEFINE_TYPE_INTRUSIVE(LoginResultPayload, accepted, message)
};

struct PaperPayload {
    std::string paper_json;
    std::string paper_hash;
    NLOHMANN_DEFINE_TYPE_INTRUSIVE(PaperPayload, paper_json, paper_hash)
};

struct PaperAckPayload {
    std::string student_id;
    std::string paper_hash; // SHA-256 integrity verification[cite: 1]
    NLOHMANN_DEFINE_TYPE_INTRUSIVE(PaperAckPayload, student_id, paper_hash)
};

struct KeyReleasePayload {
    std::string hex_key; // Broadcasted 128-bit key[cite: 1]
    NLOHMANN_DEFINE_TYPE_INTRUSIVE(KeyReleasePayload, hex_key)
};

struct SubmitPayload {
    std::string student_id;
    std::string answers_json;
    NLOHMANN_DEFINE_TYPE_INTRUSIVE(SubmitPayload, student_id, answers_json)
};

} // namespace secureexam

#endif
