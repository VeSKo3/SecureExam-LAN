# SecureExam-LAN

SecureExam-LAN is a desktop platform for running exams over a local network. Teachers can generate question papers from course materials, assign paper sets, approve decryption, and review submissions. Students use a separate portal to receive their assigned paper and submit their answer sheet.

The Python apps use a custom binary protocol (EX) over TLS. **Students can download their encrypted papers before the exam, but only the teacher can release the keys.** This separates network transfer time from the start of the exam.

[Run locally](#run-locally-on-windows) · [Run a LAN exam](#run-a-lan-exam) · [Security](#authentication-authorization-and-integrity) · [Tests](#tests)

## Screenshots

### Teacher Workstation

The **Reference Material** tab is the starting point for importing course PDFs and PowerPoint slides. The other tabs handle exam setup, question review, delivery, and submissions.

![SecureExam-LAN Teacher Workstation on the Reference Material tab](docs/screenshots/teacher.jpg)

### Student Portal

The portal brings together sign-in, exam details, answer sheet upload, and submission receipts. **Settings** holds the teacher server address and certificate options.

![SecureExam-LAN Student Portal before sign-in](docs/screenshots/student.jpg)

## Run locally on Windows

From the repository root, create a Python environment and install the dependencies:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r question-paper-generator\requirements.txt -r student-side\requirements.txt
```

Launch each app in its own PowerShell window from the repository root:

```powershell
# Teacher Workstation
.\.venv\Scripts\python.exe question-paper-generator\gui.py

# Student Portal (separate window)
.\.venv\Scripts\python.exe student-side\student_login.py
```

You can open both interfaces before setting up an exam or starting the server. Both apps run in Python without a C++ build. A single set can use the offline fallback. For multiple sets or model-based generation, start Ollama and check that the model tag in [config.py](question-paper-generator/config.py) is installed locally with `ollama list`.

## Run a LAN exam

1. **Prepare the paper.** Import PDFs or PowerPoint slides in **Reference Material**. Try the [Computer Networks samples](question-paper-generator/sample_reference_materials/Computer_Networks/). BM25 retrieves relevant passages for the local model. Configure difficulty, marks and the number of sets, then review and export the questions.
2. **Assign sets.** In **Exam Network**, create student accounts and save the assignments. The number of paper sets can differ from the number of students. The workstation can distribute sets evenly across the roster.
3. **Connect the clients.** Create a certificate for the teacher computer's LAN IP address or DNS name. Share only the public `.pem` certificate with students. Start the server (default TCP port `8085`). In the Student Portal's **Settings**, enter the matching address and port, then choose the certificate. Use the teacher's LAN address on other computers, since `127.0.0.1` points to the student's own machine.
4. **Start the exam.** Students sign in and wait while their encrypted papers download. Once the server verifies receipt, the teacher selects students and clicks **Distribute Key to Selected Students**. Each portal decrypts its assigned PDF and opens it in the default viewer.
5. **Collect answers.** Students submit a PDF, DOCX or ZIP file up to 25 MiB. The server rejects duplicate submissions unless the teacher permits resubmission. Teachers can review and export files in **Student Submissions** and reopen saved exams under **Earlier Sessions**.

## Authentication, authorization and integrity

| Step | What the Python apps check |
| --- | --- |
| Server identity | The [Student Portal](student-side/student_login.py) verifies the teacher's certificate and host name before sending credentials over TLS 1.2 or later. |
| Student identity | The server checks the roster ID and password and allows one active connection per student ID. [Password verification](question-paper-generator/exam_security.py) uses PBKDF2-HMAC-SHA-256 with a random 16-byte salt, 600,000 iterations and constant-time comparison. After a successful legacy login, the server attempts to upgrade the old SHA-256 verifier. |
| Paper integrity | The portal computes SHA-256 over the encrypted payload and returns the digest and student ID in `PAPER_ACK`. The [EX server](question-paper-generator/network_protocol.py) checks both before queuing a key request. |
| Key authorization | A matching digest confirms that the portal acknowledged the expected encrypted payload. The teacher must still approve the pending request for that connected student and IP address. The server releases the key once for that request. AES-128-GCM authenticates the encrypted paper during decryption. |
| Submission integrity | The server rejects submissions under a different student ID. It hashes the received file and returns a receipt with a submission ID, timestamp, size and SHA-256 digest. The portal checks the student, exam, file size and digest against the local submission. |

The [SQLite database](common/database.py) stores submission records so students can retrieve their status after reconnecting. The receipt digest lets a student compare a local file with the accepted upload.

These checks describe the Python apps. The [C++ protocol demo](secureexam-cpp/README.md) uses a separate implementation with automatic key release.

## Tests

Run these commands from the repository root after installing the Python dependencies.

```powershell
.\.venv\Scripts\python.exe -m unittest tests_distribution_and_key_release tests_exam_workflow tests_session_management
.\.venv\Scripts\python.exe tests_submission_system.py
```

The first command covers paper allocation, key release, exam configuration and session storage. The second runs the submission workflow, including concurrent uploads, duplicate rejection and checks for mismatched student IDs.

## Project folders

| Folder | Contents |
| --- | --- |
| [`question-paper-generator/`](question-paper-generator/) | [Teacher Workstation and exam server setup](question-paper-generator/README.md) |
| [`student-side/`](student-side/) | [Student Portal setup and workflow](student-side/README.md) |
| [`common/`](common/) | SQLite submission storage and shared file handling |
| [`secureexam-cpp/`](secureexam-cpp/) | [C++ implementation and build instructions](secureexam-cpp/README.md) |

Exam workflow and security documentation co-authored by [@SahaScripts](https://github.com/SahaScripts).
