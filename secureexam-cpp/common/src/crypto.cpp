#include "common/crypto.hpp"
#include <openssl/evp.h>
#include <openssl/rand.h>
#include <openssl/sha.h>
#include <iomanip>
#include <sstream>
#include <stdexcept>

namespace secureexam {

std::string Crypto::sha256_string(const std::string& data) {
    unsigned char hash[SHA256_DIGEST_LENGTH];
    SHA256(reinterpret_cast<const unsigned char*>(data.data()), data.size(), hash);
    std::stringstream ss;
    for (int i = 0; i < SHA256_DIGEST_LENGTH; ++i) {
        ss << std::hex << std::setw(2) << std::setfill('0') << static_cast<int>(hash[i]);
    }
    return ss.str();
}

std::vector<uint8_t> Crypto::random_aes_128_key() {
    std::vector<uint8_t> key(16);
    if (RAND_bytes(key.data(), static_cast<int>(key.size())) != 1) {
        throw std::runtime_error("Could not generate AES-128 key");
    }
    return key;
}

std::string Crypto::sha256(const std::vector<uint8_t>& data) {
    unsigned char hash[SHA256_DIGEST_LENGTH];
    SHA256(data.data(), data.size(), hash);
    std::stringstream ss;
    for (int i = 0; i < SHA256_DIGEST_LENGTH; ++i) {
        ss << std::hex << std::setw(2) << std::setfill('0') << static_cast<int>(hash[i]);
    }
    return ss.str();
}

AesGcmCiphertext Crypto::encrypt_aes_gcm(const std::vector<uint8_t>& plaintext, const std::vector<uint8_t>& key) {
    AesGcmCiphertext result;
    result.iv.resize(12);
    RAND_bytes(result.iv.data(), 12); // 96-bit IV[cite: 1]

    result.ciphertext.resize(plaintext.size());
    result.tag.resize(16); // 128-bit authentication tag[cite: 1]

    EVP_CIPHER_CTX* ctx = EVP_CIPHER_CTX_new();
    EVP_EncryptInit_ex(ctx, EVP_aes_128_gcm(), nullptr, nullptr, nullptr);
    EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_SET_IVLEN, 12, nullptr);
    EVP_EncryptInit_ex(ctx, nullptr, nullptr, key.data(), result.iv.data());

    int len = 0;
    EVP_EncryptUpdate(ctx, result.ciphertext.data(), &len, plaintext.data(), static_cast<int>(plaintext.size()));
    
    int final_len = 0;
    EVP_EncryptFinal_ex(ctx, result.ciphertext.data() + len, &final_len);
    EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_GET_TAG, 16, result.tag.data());

    EVP_CIPHER_CTX_free(ctx);
    return result;
}

bool Crypto::decrypt_aes_gcm(const AesGcmCiphertext& cipher, const std::vector<uint8_t>& key, std::vector<uint8_t>& out_plaintext) {
    EVP_CIPHER_CTX* ctx = EVP_CIPHER_CTX_new();
    EVP_DecryptInit_ex(ctx, EVP_aes_128_gcm(), nullptr, nullptr, nullptr);
    EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_SET_IVLEN, static_cast<int>(cipher.iv.size()), nullptr);
    EVP_DecryptInit_ex(ctx, nullptr, nullptr, key.data(), cipher.iv.data());

    out_plaintext.resize(cipher.ciphertext.size());
    int len = 0;
    EVP_DecryptUpdate(ctx, out_plaintext.data(), &len, cipher.ciphertext.data(), static_cast<int>(cipher.ciphertext.size()));

    EVP_CIPHER_CTX_ctrl(ctx, EVP_CTRL_GCM_SET_TAG, static_cast<int>(cipher.tag.size()), const_cast<uint8_t*>(cipher.tag.data()));

    int final_len = 0;
    int ret = EVP_DecryptFinal_ex(ctx, out_plaintext.data() + len, &final_len);
    EVP_CIPHER_CTX_free(ctx);

    return ret > 0; // Return false if authentication tag verification fails[cite: 1]
}

} // namespace secureexam
