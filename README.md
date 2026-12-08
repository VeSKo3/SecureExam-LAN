# SecureExam-LAN

SecureExam-LAN is a desktop platform for running exams over a local network. Teachers can generate question papers from course materials, assign paper sets, approve decryption, and review submissions. Students use a separate portal to receive their assigned paper and submit their answer sheet.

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

Ollama is needed for language model generation. You can open both interfaces before setting up an exam or starting the server.

## How it works

- **Paper preparation:** BM25 retrieval selects relevant excerpts from course PDFs and PowerPoint slides for a locally hosted language model. Teachers review the questions and assign paper sets to their roster.
- **Exam delivery:** The Python exam server uses the custom binary EX protocol over TLS. Students receive an AES-GCM encrypted PDF, and the teacher approves release of its decryption key after the server verifies the student's receipt of the encrypted paper.
- **Submissions:** The server stores accepted answer sheets and returns a receipt with a submission ID, timestamp, and SHA-256 file hash. Teachers can revisit saved exams in **Earlier Sessions**.

## Project folders

| Folder | Contents |
| --- | --- |
| [`question-paper-generator/`](question-paper-generator/) | [Teacher Workstation and exam server setup](question-paper-generator/README.md) |
| [`student-side/`](student-side/) | [Student Portal setup and workflow](student-side/README.md) |
| [`common/`](common/) | SQLite submission storage and shared file handling |
| [`secureexam-cpp/`](secureexam-cpp/) | [C++ implementation and build instructions](secureexam-cpp/README.md) |
