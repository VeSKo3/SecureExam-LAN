# SecureExam-LAN C++ Protocol Engine

Modular C++20 implementation of the **SecureExam-LAN** protocol stack[cite: 1].

The server now supports SHA-256 digest login and per-student encrypted PDF source files under `teacher-data`. It expects `students.json` and `papers/<student_id>.pdf`; launch it from the repository root so the data folder resolves. The separate Tkinter login screen is in `student-side/student_login.py` and speaks the manually implemented `EX` 8-byte frame protocol. The server encrypts each PDF with AES-128-GCM, verifies a SHA-256 acknowledgement of the encrypted frame payload, and releases the session key in `KEY_RELEASE`.

## Prerequisites
* C++20 Compliant Compiler (`g++`, `clang++`, or `MSVC`)
* CMake >= 3.20
* OpenSSL Development Libraries

## Build Instructions

```bash
mkdir build && cd build
cmake ..
cmake --build .
