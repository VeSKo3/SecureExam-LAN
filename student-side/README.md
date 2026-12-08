# SecureExam-LAN Student Side

This is the independent student login client for the isolated LAN. It uses the custom 8-byte `EX` TCP frame protocol implemented in `../secureexam-cpp`. This folder contains only the student app; keep the teacher's private `teacher-data` folder on the teacher computer.

## Demo login accounts

The teacher creates accounts and assigns paper sets in **Exam Network**. The student app checks the teacher's certificate and uses TLS throughout the exam. It opens a local temporary PDF after the teacher releases the paper key.

## Build (Windows, Visual Studio Developer PowerShell)

1. Install CMake, Visual Studio C++ workload, OpenSSL development files, standalone Asio, and nlohmann-json.
2. Build the existing protocol project:

```powershell
cd ..\secureexam-cpp
cmake -S . -B build -DCMAKE_TOOLCHAIN_FILE="$env:VCPKG_ROOT\scripts\buildsystems\vcpkg.cmake"
cmake --build build --config Release
```

3. Install the small AES-GCM package and launch the independent student login page:

```powershell
python -m pip install -r requirements.txt
python student_login.py
```

Use **Choose…** beside **Teacher Certificate** to select the public `.pem` file from your teacher. Enter the IPv4 address or DNS name the teacher provided, along with your student ID and password. The address must match the certificate. The app opens the paper in the default PDF viewer after key release.

### Submitting Answer Sheets:
1. Students browse their completed answer sheet file (`.pdf`, `.docx`, or `.zip` up to 25 MB).
2. The selected filename and size are displayed.
3. Clicking **Submit Answer Sheet** prompts for confirmation (warning that only one final submission is permitted per examination).
4. After submission, the client displays an official submission receipt with server-generated UTC and local timestamp, unique submission ID, and SHA-256 digest.
5. The submission status persists across logouts, restarts, and application closes.

The teacher assigns papers and starts the Python server on TCP 8085 in **Exam Network**. Teachers review and export submissions in **Student Submissions** or revisit them in **Earlier Sessions**.

After a successful upload, the student client checks that the server receipt matches the student's ID, active exam, uploaded file size, and local SHA-256 digest. The receipt shows its submission ID, local and UTC timestamps, filename, size, and digest. **Refresh Status / Receipt** retrieves the saved server record after reconnecting; **Save Receipt as Text...** exports a local copy. A recorded submission locks the upload controls for that exam.

## Security scope

The app requires an authenticated TLS connection to the teacher server. Obtain the public certificate directly from the teacher. The server releases the active student session on disconnect, and accepted submissions remain recorded.
