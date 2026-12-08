# SecureExam-LAN — Local Examination Paper Generation System

SecureExam-LAN is an automated examination generation system designed for university faculty. It generates Continuous Assessment Test (CAT) question papers adhering to the official **Vellore Institute of Technology (VIT)** layout, using locally hosted AI (**Ollama** with **Qwen 3 8B**) and grounded in course reference materials (PDFs).

---

## Key Features

1. **Reference Material Ingestion**:
   - Recursively discovers, extracts, normalizes, and chunks searchable PDFs and PowerPoint `.pptx` slides from any subject folder.
   - Page-by-page extraction with source document and page number tracking.
   - SHA256-based caching prevents redundant re-extraction of unchanged documents.
   - Error detection for corrupted, empty, or password-protected PDFs with OCR fallback messaging.

2. **Grounding & Retrieval (BM25 Engine)**:
   - Zero-cloud, local BM25 ranking algorithm.
   - Syllabus and topic grounding verification: alerts faculty if requested topics lack supporting reference material.
   - Every generated question contains traceable source document and page citations.

3. **Accurate VIT Continuous Assessment Test Layout**:
   - Institutional header: VIT seal emblem, university designation, School name, Assessment name, and Semester.
   - Right-side rounded boxes: `REG.NO.`, `SLOT`, and `Session`.
   - Two-column examination metadata layout.
   - General instructions and Course Outcomes (CO) mapping.
   - Bordered question table (`Q. No`, `Question`, `M`, `CO`, `BL`).
   - Clean subquestions (a, b) with individual marks, multi-line wrapping, and page continuation.
   - Dynamic `Page X of Y` footer and centered completion marker (`*****************************`).

4. **Interactive Teacher Review & Editing**:
   - Inspect all generated questions in a tree view.
   - Edit question text, marks, CO, or Bloom's Taxonomy level directly.
   - Source Evidence Inspector: view exact PDF text snippets and page numbers for each question.
   - Regenerate individual questions without altering the rest of the paper.
   - Real-time mark tally and validation before final export.

5. **Publication Export**:
   - Generates publication-grade **PDF** via ReportLab.
   - Saves complete structured JSON and provenance metadata (`_Sources.json`).

6. **Earlier Sessions**:
   - Browse saved sessions, PDFs, and submissions; preview PDFs in the application and keep notes with each session.

7. **Exam Network Protocol**:
   - The teacher app saves salted password verifiers and paper assignments in the private `../teacher-data` folder.
   - The Python EX server on TCP 8085 sends each assigned PDF in an AES-128-GCM encrypted `PAPER` frame and releases its key after a SHA-256 integrity acknowledgment. The same server receives answer sheets and returns saved submission receipts.
   - The independent student login app verifies and decrypts the PDF, then opens it in the default PDF viewer.

8. **Student Login & Individual Papers**:
   - Exam Network offers account import, paper set assignment, and server controls.
   - The separate `../student-side` app uses the custom `EX` frames on TCP 8085 for assigned paper delivery and answer-sheet submission.
   - The Python server reserves a student ID for the duration of its connection. The student app verifies the teacher's certificate before authentication, and TLS protects the entire connection.

---

## Project Structure

```
CNProject/
├── assets/
│   └── vit_logo.png                    # VIT header emblem asset
├── sample_reference_materials/         # Sample subject PDFs for testing
│   ├── Computer_Networks/
│   ├── Physics/
│   └── Problematic/                    # Empty & corrupted test files
├── generated_question_papers/          # Output directory for finalized papers
│   └── <Subject>/
│       ├── Question_Paper_Set_1.pdf
│       ├── Question_Paper_Set_1.json
│       ├── Question_Paper_Set_1_Sources.json
│       └── Question_Paper_Set_1_Answer_Key.pdf
├── config.py                           # Central configuration & presets
├── pdf_processor.py                    # PyMuPDF extraction, chunking & caching
├── retriever.py                        # BM25 indexing & syllabus grounding checks
├── generator.py                        # Ollama prompt engineering & structured JSON
├── validator.py                        # Marks, schema, and taxonomy validation
├── renderer_pdf.py                     # ReportLab VIT question paper PDF renderer
├── renderer_latex.py                   # LaTeX .tex generator and pdflatex compiler
├── gui.py                              # Tkinter Teacher Interface
├── network_protocol.py                 # EX binary frame codec and threaded teacher server
├── network_client.py                   # Launcher for the student app with preset connection details
├── main.py                             # Main entrypoint (GUI + CLI + Legacy)
├── requirements.txt                    # Project dependencies
└── README.md                           # Documentation
```

---

## Installation & Setup on Windows

### 1. Prerequisites
- **Python 3.10+** (Python 3.13 supported)
- **Ollama** installed on Windows: [https://ollama.com/download](https://ollama.com/download)
- *(Optional)* MiKTeX or TeXLive if you wish to compile `.tex` files manually via pdflatex.

### 2. Virtual Environment Setup
Open PowerShell in the project directory:

```powershell
# Create virtual environment
py -3 -m venv .venv

# Activate virtual environment
.\.venv\Scripts\Activate.ps1

# Install dependencies
python -m pip install -r requirements.txt
```

### 3. Setting Up Ollama & Qwen 3 8B
In a separate terminal or command prompt:

```powershell
# Start Ollama service
ollama serve

# Pull the Qwen 3 8B model
ollama pull qwen3:8b
```

> **Note**: If Ollama is offline or unavailable, SecureExam-LAN automatically activates its deterministic grounding fallback mode, allowing you to test and export full papers without interruptions.

---

## Running the Application

### Option A: Launch Interactive Teacher GUI (Recommended)
```powershell
python main.py
```
Or directly:
```powershell
python gui.py
```

### Option D: Student login, paper delivery, and submissions over LAN (Python server)
1. Generate a paper and choose the number of sets. Multiple sets use the configured Ollama model to create distinct questions while keeping the question numbers and topics fixed. Review the generated sets and optional answer keys under **Earlier Sessions** before distributing the paper.
2. Open **Exam Network**, enter or import `student_id,password` rows, then click **Assign Paper Sets & Save Accounts**. The initial assignment cycles through the sets in ASCII roll-number order. Later additions keep existing placements and choose randomly among the least-used eligible sets. Click **Start Server** in **Exam Network** to serve papers and collect submissions on TCP 8085.
3. On each student computer on the same private Wi-Fi, run `python student_login.py` from `../student-side`, enter the teacher's LAN IP, and log in with the roster credentials.
4. The Python server permits one active session per student and releases the session when the client disconnects. Submission records are stored in the active session folder's SQLite database, so a new assignment run starts with fresh submission status while older session folders remain available. After submission, the student can refresh and save the server receipt from the student client.

Before starting the server for the first time, click **Create Certificate** in **Exam Network** and enter the IPv4 address or DNS name students will use. Click **Export Certificate** and give students the public `.pem` file through a trusted channel. Students select it with **Choose…** beside **Teacher Certificate** and connect using the exact same address or name. Use `127.0.0.1` on both sides for a test on one PC. Keep the private identity file on the teacher PC.

The Python server requires TLS. Use the updated student app. On successful login, the server upgrades a legacy SHA-256 account to a salted PBKDF2 verifier.

### Option B: Headless CLI Mode
```powershell
python main.py --cli --folder "sample_reference_materials\Computer_Networks" --subject "Computer Networks" --marks 50 --questions 5
```

### Option C: Run Original Legacy Generator
```powershell
python main.py --legacy --papers 1 --subject "Physics - Mechanics"
```

---

## Step-by-Step Teacher Workflow (GUI)

1. **Step 1: Ingest Reference Materials**
   - In Tab 1 (*Reference Material*), click **Browse Folder...** and select a folder containing subject PDFs (e.g., `sample_reference_materials/Computer_Networks`).
   - Click **Scan & Ingest PDFs**.
   - Review the document status table to verify pages, chunk counts, and absence of errors.

2. **Step 2: Configure Exam & Syllabus**
   - In Tab 2 (*Exam Configuration*), select a Subject Preset (e.g., *Computer Networks* or *Physics*) or enter custom details.
   - Adjust the Examination Metadata (Assessment, Semester, Slot, Session, Course Code, Duration, Maximum Marks).
   - Enter a question range such as `[1-4,9,10]` and its topics. Use **Add Topic Group** until every question has exactly one group. Click **Verify Topic Grounding in PDFs** to check reference support.
   - Click **Generate Exam Questions**.

3. **Step 3: Review, Edit & Export**
   - In Tab 3 (*Question Review & Export*), select questions from the table to view their details.
   - Edit the wording, marks, Course Outcome (CO), or Bloom's Taxonomy Level (BL).
   - Click **Regenerate This Q** if you want to replace a specific question using the local model.
   - Check the Source Evidence Inspector to view the underlying PDF passage.
   - Click **Finalize & Export VIT Paper**.
   - The system exports the PDF, optional Answer Key, and JSON metadata to the selected session's export folder.
   - Click **Open Generated PDF** to view the completed paper immediately.

