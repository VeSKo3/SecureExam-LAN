# SecureExam-LAN Framing & State Protocol Specification

## 1. Binary Frame Header Specification (8 Bytes)
Every application-layer TCP frame exchanged between client and server starts with an 8-byte fixed header[cite: 1]:

+-------------------+-------------------+-------------------+-------------------+
|  Magic Byte 0 ('E')|  Magic Byte 1 ('X')| MsgType (uint8_t) |  Flags (uint8_t)  |
+-------------------+-------------------+-------------------+-------------------+
|                            Payload Length (uint32_t BE)                       |
+-------------------------------------------------------------------------------+

* **Magic Bytes**: 2 bytes fixed to `0x45 0x58` ASCII identifier (`EX`)[cite: 1].
* **MsgType**: 1 byte operational command enum[cite: 1].
* **Flags**: 1 byte bitmask (`0x00` = Cleartext JSON, `0x01` = AES-128-GCM Encrypted)[cite: 1].
* **Payload Length**: 4 bytes unsigned integer (Big-Endian network byte order)[cite: 1].

## 2. Message Types (`MsgType`)
* `0x01` - `HELLO`: Initial connection handshake[cite: 1].
* `0x02` - `AUTH`: Student login request (`student_id`, `password_sha256`); server replies with the same message type carrying `accepted` and `message` fields.
* `0x03` - `PAPER`: Per-student PDF bytes encrypted with AES-128-GCM. Payload is `IV (12 bytes) || tag (16 bytes) || ciphertext`; `Flags::ENCRYPTED` is set.
* `0x04` - `PAPER_ACK`: Integrity acknowledgement containing student ID and SHA-256 digest of the encrypted PAPER payload.
* `0x05` - `READY`: Server confirmation after the encrypted payload has been acknowledged and the key released.
* `0x06` - `KEY_RELEASE`: Cleartext JSON containing the per-session AES-128 key in hex; in this basic demo it follows PAPER_ACK immediately.
* `0x07` - `SUBMIT`: Student answer script submission[cite: 1].
* `0x08` - `SUBMIT_ACK`: Server confirmation of received submission[cite: 1].

## 3. Stateful Client Lifecycle Transitions
State sequence strictly enforced by the server session manager[cite: 1]:
`CONNECTED` -> `AUTHENTICATED` -> `PAPER_BUFFERED` -> `READY` -> `KEY_RECEIVED` -> `EXAM_RUNNING` -> `SUBMITTED`[cite: 1].

## 4. Current Student Login Demonstration
The desktop demonstration exchanges `HELLO`, sends a SHA-256 password digest in `AUTH`, receives its assigned encrypted PDF in `PAPER`, verifies the encrypted payload digest, and returns `PAPER_ACK`. The server then sends `KEY_RELEASE` followed by `READY`; the student decrypts the PDF with AES-128-GCM and opens it. A student ID remains reserved until the teacher stops the server. The key-release frame and password digest are cleartext, and the TCP channel is not TLS protected.
