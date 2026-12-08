#include "common/crypto.hpp"
#include <cassert>
#include <iostream>

int main() {
    using namespace secureexam;

    std::vector<uint8_t> key = {0x10, 0x20, 0x30, 0x40, 0x50, 0x60, 0x70, 0x80, 0x90, 0xA0, 0xB0, 0xC0, 0xD0, 0xE0, 0xF0, 0x01};
    std::string text = "Confidential Exam Paper Content";
    std::vector<uint8_t> plain(text.begin(), text.end());

    AesGcmCiphertext cipher = Crypto::encrypt_aes_gcm(plain, key);

    // 1. Valid Decryption Test
    std::vector<uint8_t> decrypted;
    bool status = Crypto::decrypt_aes_gcm(cipher, key, decrypted);
    assert(status);
    assert(decrypted == plain);

    // 2. Tamper Detection Test (Modifying ciphertext)[cite: 1]
    cipher.ciphertext[0] ^= 0xFF; 
    std::vector<uint8_t> tampered_decrypted;
    bool tamper_status = Crypto::decrypt_aes_gcm(cipher, key, tampered_decrypted);
    assert(!tamper_status); // Authentication tag verification must fail[cite: 1]

    std::cout << "[TEST PASSED] AES-GCM Integrity & Tamper Detection Verification\n"; //[cite: 1]
    return 0;
}