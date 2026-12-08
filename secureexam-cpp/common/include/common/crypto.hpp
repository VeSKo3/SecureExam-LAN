#ifndef SECUREEXAM_CRYPTO_HPP
#define SECUREEXAM_CRYPTO_HPP

#include <vector>
#include <string>
#include <cstdint>

namespace secureexam {

struct AesGcmCiphertext {
    std::vector<uint8_t> iv;         // 12 bytes[cite: 1]
    std::vector<uint8_t> tag;        // 16 bytes[cite: 1]
    std::vector<uint8_t> ciphertext;
};

class Crypto {
public:
    static std::string sha256_string(const std::string& data);
    static std::vector<uint8_t> random_aes_128_key();
    static std::string sha256(const std::vector<uint8_t>& data);
    
    static AesGcmCiphertext encrypt_aes_gcm(
        const std::vector<uint8_t>& plaintext, 
        const std::vector<uint8_t>& key
    ); //[cite: 1]

    static bool decrypt_aes_gcm(
        const AesGcmCiphertext& cipher, 
        const std::vector<uint8_t>& key,
        std::vector<uint8_t>& out_plaintext
    ); //[cite: 1]
};

} // namespace secureexam

#endif
