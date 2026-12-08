"""
SecureExam-LAN Student Application: Login, Encrypted Paper Delivery & Answer Sheet Submission.
Features:
- Connects to Teacher Exam Server over TCP with EX 8-byte frame protocol
- AES-128-GCM paper decryption and viewing
- Answer sheet file selection (PDF, DOCX, ZIP) with size validation and preview
- Single submission restriction enforced both client-side and server-side
- Persistent submission status across logout, restart, and re-login
- Detailed submission receipt display (Submission ID, UTC & Local timestamp, SHA-256 hash)
"""
import os
import sys
import json
import socket
import ssl
import struct
import hashlib
import threading
import tempfile
import base64
import datetime
from typing import Optional
import tkinter as tk
from tkinter import messagebox, ttk, filedialog
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

# Protocol Constants
MAGIC = b"EX"
HEADER = struct.Struct("!2sBBI")
MAX_PAYLOAD = 36 * 1024 * 1024  # 25 MiB files expand when base64 encoded in SUBMIT JSON
MAX_UPLOAD_SIZE = 25 * 1024 * 1024  # 25 MB
ALLOWED_EXTENSIONS = {".pdf", ".docx", ".zip"}

# The student portal uses the teacher workstation's paper-and-ink palette with
# blue accents so the two applications feel related at a glance.
DESK = "#e5ebf0"
PANEL = "#f0f4f7"
UI_PAPER = "#fbfdff"
INK = "#263443"
MUTED_INK = "#5b6b7b"
RULE = "#9eb2c5"
ACCENT = "#204e78"
ACCENT_HOVER = "#326891"
ACCENT_PRESSED = "#173b5e"
PALE_BLUE = "#bfd8eb"

# Message Types
HELLO = 0x01
AUTH = 0x02
PAPER = 0x03
PAPER_ACK = 0x04
READY = 0x05
KEY_RELEASE = 0x06
SUBMIT = 0x07
SUBMIT_ACK = 0x08
SUBMISSION_STATUS_REQ = 0x09
SUBMISSION_STATUS_RESP = 0x0A


def send_frame(sock: socket.socket, kind: int, payload: bytes = b"", flags: int = 0):
    sock.sendall(HEADER.pack(MAGIC, kind, flags, len(payload)) + payload)


def recv_exact(sock: socket.socket, size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        part = sock.recv(size - len(data))
        if not part:
            raise ConnectionError("Teacher server closed the session")
        data.extend(part)
    return bytes(data)


def recv_frame(sock: socket.socket):
    raw = recv_exact(sock, HEADER.size)
    magic, kind, flags, length = HEADER.unpack(raw)
    if magic != MAGIC or length > MAX_PAYLOAD:
        raise ValueError(f"Invalid protocol frame header (magic={magic}, length={length})")
    return kind, flags, recv_exact(sock, length)


def format_iso_timestamp(iso_str: str) -> str:
    """Converts UTC ISO timestamp to a readable local string."""
    try:
        dt = datetime.datetime.fromisoformat(iso_str)
        local_dt = dt.astimezone()
        return local_dt.strftime("%Y-%m-%d %I:%M:%S %p %Z")
    except Exception:
        return iso_str


class StudentApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("SecureExam-LAN — Student Client")
        self.root.geometry("760x800")
        self.root.minsize(520, 440)

        # Application State
        self.host = tk.StringVar(value="127.0.0.1")
        self.port = tk.IntVar(value=8085)
        self.teacher_certificate = tk.StringVar()
        self.student_id = tk.StringVar()
        self.password = tk.StringVar()
        
        self.sock: Optional[socket.socket] = None
        self._socket_lock = threading.Lock()
        self.current_exam_id = "EXAM_MAIN"
        self.current_exam_name = "SecureExam Final Examination"
        self.pdf_path: Optional[str] = None
        self.selected_file_path: Optional[str] = None
        self.has_submitted = False
        self.submission_record: Optional[dict] = None

        self._setup_styles()
        self._build_ui()

    def _setup_styles(self):
        style = ttk.Style(self.root)
        style.theme_use('clam')
        self.root.configure(background=DESK)
        style.configure('.', background=PANEL, foreground=INK, font=('Segoe UI', 9))
        style.configure('Masthead.TFrame', background=ACCENT)
        style.configure('Masthead.TLabel', background=ACCENT, foreground=UI_PAPER, font=('Georgia', 18, 'bold'))
        style.configure('MastheadDetail.TLabel', background=ACCENT, foreground=PALE_BLUE, font=('Segoe UI', 10))
        style.configure('Masthead.TSeparator', background=PALE_BLUE)
        style.configure('Title.TLabel', foreground=ACCENT, font=('Georgia', 14, 'bold'))
        style.configure('Heading.TLabel', foreground=ACCENT, font=('Georgia', 11, 'bold'))
        style.configure('SubHeading.TLabel', foreground=ACCENT, font=('Segoe UI', 10, 'bold'))
        style.configure('TLabelframe', bordercolor=RULE, lightcolor=PANEL, darkcolor=PANEL)
        style.configure('TLabelframe.Label', foreground=ACCENT, font=('Georgia', 10, 'bold'))
        style.configure('TButton', background=UI_PAPER, bordercolor=RULE, lightcolor=UI_PAPER, darkcolor=RULE, padding=(7, 3))
        style.map('TButton', background=[('disabled', PANEL), ('pressed', DESK), ('active', PALE_BLUE)],
                  foreground=[('disabled', MUTED_INK)], bordercolor=[('focus', ACCENT)])
        style.configure('Primary.TButton', background=ACCENT, foreground=UI_PAPER, bordercolor=ACCENT,
                        lightcolor=ACCENT, darkcolor=ACCENT_PRESSED, font=('Segoe UI', 9, 'bold'), padding=(9, 6))
        style.map('Primary.TButton', background=[('disabled', DESK), ('pressed', ACCENT_PRESSED), ('active', ACCENT_HOVER)],
                  foreground=[('disabled', MUTED_INK)], bordercolor=[('disabled', RULE), ('focus', PALE_BLUE)])
        style.configure('TEntry', fieldbackground=UI_PAPER, bordercolor=RULE, insertcolor=INK,
                        lightcolor=PANEL, darkcolor=PANEL)
        style.map('TEntry', fieldbackground=[('disabled', DESK), ('readonly', UI_PAPER)],
                  bordercolor=[('focus', ACCENT)])
        style.configure('Vertical.TScrollbar', background=DESK, troughcolor=PANEL,
                        bordercolor=RULE, arrowcolor=ACCENT)
        style.map('Vertical.TScrollbar', background=[('pressed', RULE), ('active', PALE_BLUE)])
        style.configure('Success.TLabel', font=('Segoe UI', 10, 'bold'), foreground='#256044')
        style.configure('Pending.TLabel', font=('Segoe UI', 10, 'bold'), foreground='#81500f')

    def _build_ui(self):
        masthead = ttk.Frame(self.root, style='Masthead.TFrame', padding=(18, 9))
        masthead.pack(fill=tk.X)
        ttk.Label(masthead, text="SecureExam-LAN", style='Masthead.TLabel').pack(side=tk.LEFT)
        ttk.Label(masthead, text="Student Portal", style='MastheadDetail.TLabel').pack(side=tk.LEFT, padx=(16, 0))
        ttk.Button(masthead, text="Settings", command=self._open_settings).pack(side=tk.RIGHT)
        ttk.Separator(self.root, style='Masthead.TSeparator').pack(fill=tk.X)

        body = ttk.Frame(self.root)
        body.pack(fill=tk.BOTH, expand=True, padx=12, pady=8)
        canvas = tk.Canvas(body, background=PANEL, highlightthickness=0, yscrollincrement=24)
        scrollbar = ttk.Scrollbar(body, orient=tk.VERTICAL, command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.container = ttk.Frame(canvas, padding=16)
        window = canvas.create_window(0, 0, anchor=tk.NW, window=self.container)
        canvas.bind('<Configure>', lambda event: canvas.itemconfigure(window, width=event.width))
        self.container.bind('<Configure>', lambda _event: canvas.configure(scrollregion=canvas.bbox('all')))
        self.root.bind('<MouseWheel>', lambda event: self._scroll_content(event, canvas), add=True)

        # Header Title
        ttk.Label(self.container, text="SecureExam-LAN Student Portal", style='Title.TLabel').pack(anchor=tk.W, pady=(0, 4))
        ttk.Label(
            self.container,
            text="Your examination paper, answer sheet, and submission receipt.",
            foreground=MUTED_INK
        ).pack(anchor=tk.W, pady=(0, 12))

        # --- SECTION 1: AUTHENTICATION FRAME ---
        self.auth_frame = ttk.LabelFrame(self.container, text=" Examination Authentication ", padding=12)
        self.auth_frame.pack(fill=tk.X, pady=(0, 10))

        id_row = ttk.Frame(self.auth_frame)
        id_row.pack(fill=tk.X, pady=3)
        ttk.Label(id_row, text="Student ID (Reg No):", width=18).pack(side=tk.LEFT)
        ttk.Entry(id_row, textvariable=self.student_id, width=32).pack(side=tk.LEFT)

        pwd_row = ttk.Frame(self.auth_frame)
        pwd_row.pack(fill=tk.X, pady=3)
        ttk.Label(pwd_row, text="Exam Password:", width=18).pack(side=tk.LEFT)
        ttk.Entry(pwd_row, textvariable=self.password, show="•", width=32).pack(side=tk.LEFT)

        btn_row = ttk.Frame(self.auth_frame)
        btn_row.pack(fill=tk.X, pady=(8, 2))
        self.btn_login = ttk.Button(btn_row, text="Log In & Download Paper", style='Primary.TButton', command=self.login)
        self.btn_login.pack(side=tk.LEFT, fill=tk.X, expand=True)

        self.lbl_login_status = ttk.Label(self.auth_frame, text="Connect to the teacher's examination network to begin.", wraplength=560)
        self.lbl_login_status.pack(anchor=tk.W, pady=(6, 0))

        # --- SECTION 2: ACTIVE EXAM DETAILS ---
        self.exam_frame = ttk.LabelFrame(self.container, text=" Active Examination Details ", padding=12)
        self.exam_frame.pack(fill=tk.X, pady=(0, 10))

        self.lbl_exam_name = ttk.Label(self.exam_frame, text="Exam: Not logged in", font=('Segoe UI', 9, 'bold'))
        self.lbl_exam_name.pack(anchor=tk.W, pady=2)

        self.lbl_student_id_info = ttk.Label(self.exam_frame, text="Student Identity: -", font=('Segoe UI', 9))
        self.lbl_student_id_info.pack(anchor=tk.W, pady=2)

        paper_actions = ttk.Frame(self.exam_frame)
        paper_actions.pack(fill=tk.X, pady=(6, 2))
        self.btn_open_paper = ttk.Button(paper_actions, text="Open Decrypted Question Paper (PDF)", state=tk.DISABLED, command=self._open_decrypted_pdf)
        self.btn_open_paper.pack(side=tk.LEFT, padx=(0, 8))

        # --- SECTION 3: SUBMIT ANSWER SHEET ---
        self.submit_frame = ttk.LabelFrame(self.container, text=" Submit Answer Sheet ", padding=12)
        self.submit_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 8))

        # Status Badge
        badge_row = ttk.Frame(self.submit_frame)
        badge_row.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(badge_row, text="Submission Status: ", font=('Segoe UI', 9, 'bold')).pack(side=tk.LEFT)
        self.lbl_sub_badge = ttk.Label(badge_row, text="Pending (Not Submitted)", style='Pending.TLabel')
        self.lbl_sub_badge.pack(side=tk.LEFT)
        self.btn_refresh_receipt = ttk.Button(badge_row, text="Refresh Status / Receipt", state=tk.DISABLED, command=self._refresh_submission_status)
        self.btn_refresh_receipt.pack(side=tk.RIGHT)

        # File Chooser
        file_box = ttk.Frame(self.submit_frame)
        file_box.pack(fill=tk.X, pady=4)
        self.btn_browse = ttk.Button(file_box, text="Browse Answer Sheet...", state=tk.DISABLED, command=self._browse_file)
        self.btn_browse.pack(side=tk.LEFT, padx=(0, 8))
        ttk.Label(self.submit_frame, text="Supported formats: PDF, DOCX, ZIP (Max 25 MB)",
                  font=('Segoe UI', 8), foreground=MUTED_INK).pack(anchor=tk.W)

        # Selected File Info
        self.lbl_selected_file = ttk.Label(self.submit_frame, text="Selected file: None", font=('Segoe UI', 9))
        self.lbl_selected_file.pack(anchor=tk.W, pady=2)

        self.lbl_selected_size = ttk.Label(self.submit_frame, text="File size: -", font=('Segoe UI', 9))
        self.lbl_selected_size.pack(anchor=tk.W, pady=2)

        # Submit Button
        self.btn_submit = ttk.Button(
            self.submit_frame,
            text="Submit Answer Sheet",
            style='Primary.TButton',
            state=tk.DISABLED,
            command=self._confirm_and_submit
        )
        self.btn_submit.pack(fill=tk.X, pady=(8, 8))

        # Submission Receipt Frame
        self.receipt_frame = ttk.LabelFrame(self.submit_frame, text=" Official Submission Receipt ", padding=10)
        self.receipt_frame.pack(fill=tk.BOTH, expand=True, pady=(4, 0))

        self.txt_receipt = tk.Text(self.receipt_frame, height=7, font=('Consolas', 9), state=tk.DISABLED,
                                   bg=UI_PAPER, fg=INK, relief=tk.FLAT, highlightbackground=RULE, highlightthickness=1)
        self.txt_receipt.pack(fill=tk.BOTH, expand=True)
        self.btn_save_receipt = ttk.Button(self.receipt_frame, text="Save Receipt as Text...", state=tk.DISABLED, command=self._save_receipt)
        self.btn_save_receipt.pack(anchor=tk.E, pady=(6, 0))

    def _scroll_content(self, event, canvas):
        # Leave text fields and their own scroll behavior alone.
        widget = event.widget
        while widget is not None and widget is not self.root:
            if isinstance(widget, (tk.Text, tk.Listbox)):
                return
            widget = widget.master
        canvas.yview_scroll(-3 if event.delta > 0 else 3, 'units')

    def _open_settings(self):
        dialog = tk.Toplevel(self.root)
        dialog.title('Teacher Connection Settings')
        dialog.configure(background=PANEL)
        dialog.geometry('500x240')
        dialog.minsize(390, 220)
        dialog.transient(self.root)
        dialog.grab_set()
        fields = ttk.Frame(dialog, padding=16)
        fields.pack(fill=tk.BOTH, expand=True)
        ttk.Label(fields, text='Teacher Connection', style='Title.TLabel').pack(anchor=tk.W, pady=(0, 8))
        ttk.Label(fields, text='Use the address and certificate supplied by your teacher.',
                  foreground=MUTED_INK).pack(anchor=tk.W, pady=(0, 10))
        row = ttk.Frame(fields)
        row.pack(fill=tk.X, pady=3)
        ttk.Label(row, text='Server address:', width=18).pack(side=tk.LEFT)
        ttk.Entry(row, textvariable=self.host).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))
        ttk.Label(row, text='Port:').pack(side=tk.LEFT)
        ttk.Entry(row, textvariable=self.port, width=7).pack(side=tk.LEFT, padx=(5, 0))
        row = ttk.Frame(fields)
        row.pack(fill=tk.X, pady=3)
        ttk.Label(row, text='Teacher certificate:', width=18).pack(side=tk.LEFT)
        ttk.Entry(row, textvariable=self.teacher_certificate, state='readonly').pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(row, text='Choose…', command=self._choose_teacher_certificate).pack(side=tk.LEFT, padx=(5, 0))
        ttk.Button(fields, text='Done', style='Primary.TButton', command=dialog.destroy).pack(anchor=tk.E, pady=(14, 0))

    def _browse_file(self):
        if self.has_submitted:
            messagebox.showinfo("Already Submitted", "You have already submitted your final answer sheet for this examination.")
            return

        filetypes = [
            ("Supported Answer Sheets", "*.pdf;*.docx;*.zip"),
            ("PDF Document (*.pdf)", "*.pdf"),
            ("Word Document (*.docx)", "*.docx"),
            ("Zip Archive (*.zip)", "*.zip"),
            ("All Files", "*.*")
        ]
        chosen = filedialog.askopenfilename(title="Select Your Completed Answer Sheet", filetypes=filetypes)
        if not chosen:
            return

        size = os.path.getsize(chosen)
        _, ext = os.path.splitext(chosen)
        ext = ext.lower()

        if ext not in ALLOWED_EXTENSIONS:
            messagebox.showerror("Unsupported File", f"Only PDF, DOCX, and ZIP files are accepted.\nSelected: {ext}")
            return

        if size == 0:
            messagebox.showerror("Empty File", "Selected file is 0 bytes. Please select a valid answer sheet.")
            return

        if size > MAX_UPLOAD_SIZE:
            mb = size / (1024 * 1024)
            messagebox.showerror("File Too Large", f"Selected file ({mb:.2f} MB) exceeds maximum allowed upload size of 25 MB.")
            return

        self.selected_file_path = chosen
        fname = os.path.basename(chosen)
        size_kb = size / 1024
        size_str = f"{size_kb:.1f} KB" if size_kb < 1024 else f"{size_kb / 1024:.2f} MB"

        self.lbl_selected_file.config(text=f"Selected file: {fname}")
        self.lbl_selected_size.config(text=f"File size: {size_str} ({size} bytes)")
        self.btn_submit.config(state=tk.NORMAL)

    def _confirm_and_submit(self):
        if not self.selected_file_path or not os.path.exists(self.selected_file_path):
            messagebox.showwarning("No File", "Please select an answer sheet file to submit.")
            return

        if self.has_submitted:
            messagebox.showinfo("Already Submitted", "An answer sheet has already been submitted. Further submissions are prohibited.")
            return

        fname = os.path.basename(self.selected_file_path)
        confirm = messagebox.askyesno(
            "Final Submission Confirmation",
            f"Are you sure you want to submit your final answer sheet?\n\n"
            f"File: {fname}\n"
            f"Exam: {self.current_exam_name} ({self.current_exam_id})\n"
            f"Student: {self.student_id.get().strip()}\n\n"
            "STRICT ONE-SUBMISSION POLICY:\n"
            "You can only submit once. Once submitted, the answer sheet CANNOT be replaced or modified.",
            icon='warning'
        )
        if not confirm:
            return

        self.btn_submit.config(state=tk.DISABLED, text="Uploading and Verifying...")
        self.btn_browse.config(state=tk.DISABLED)
        self.btn_refresh_receipt.config(state=tk.DISABLED)
        threading.Thread(target=self._submit_worker, daemon=True).start()

    def _submit_worker(self):
        try:
            with open(self.selected_file_path, "rb") as f:
                content = f.read()

            local_digest = hashlib.sha256(content).hexdigest()
            file_b64 = base64.b64encode(content).decode("ascii")
            fname = os.path.basename(self.selected_file_path)

            submit_payload = json.dumps({
                "student_id": self.student_id.get().strip(),
                "exam_id": self.current_exam_id,
                "filename": fname,
                "file_bytes_base64": file_b64
            }, separators=(",", ":")).encode("utf-8")

            with self._socket_lock:
                send_frame(self.sock, SUBMIT, submit_payload)
                kind, flags, resp_bytes = recv_frame(self.sock)

            if kind != SUBMIT_ACK:
                raise ValueError("Unexpected response frame from server during submission")

            resp = json.loads(resp_bytes.decode("utf-8"))
            if not resp.get("accepted"):
                prior = resp.get("submission")
                if prior and prior.get("student_id") == self.student_id.get().strip() and prior.get("exam_id") == self.current_exam_id:
                    self.root.after(0, lambda r=prior: self._on_submission_status({
                        "student_id": r.get("student_id"),
                        "exam_id": r.get("exam_id"),
                        "has_submitted": True,
                        "submission": r,
                    }))
                    return
                raise PermissionError(resp.get("message", "Submission rejected by server"))

            # Success!
            record = resp.get("submission")
            if not record:
                raise ValueError("The server accepted the upload but did not return a submission receipt")
            if record.get("student_id") != self.student_id.get().strip():
                raise ValueError("The returned receipt does not match this student account")
            if record.get("exam_id") != self.current_exam_id:
                raise ValueError("The returned receipt does not match the active examination")
            if record.get("file_hash_sha256") != local_digest or record.get("file_size") != len(content):
                raise ValueError("The receipt integrity details do not match the uploaded answer sheet")
            self.root.after(0, lambda r=record: self._on_submission_success(r))
        except Exception as exc:
            self.root.after(0, lambda e=str(exc): self._on_submission_failure(e))

    def _on_submission_success(self, record: dict):
        self.has_submitted = True
        self.submission_record = record
        self.btn_submit.config(state=tk.DISABLED, text="Submitted (Final)")
        self.btn_browse.config(state=tk.DISABLED)
        self.btn_refresh_receipt.config(state=tk.NORMAL)
        self.lbl_sub_badge.config(text="Submitted ✓", style='Success.TLabel')
        
        self._render_receipt(record)
        messagebox.showinfo(
            "Submission Successful",
            f"Your answer sheet was safely received and recorded on the server!\n\n"
            f"Submission ID: {record.get('submission_id')}\n"
            f"Timestamp (UTC): {record.get('submission_timestamp_utc')}\n"
            f"SHA-256: {record.get('file_hash_sha256')}\n\n"
            "Use Save Receipt as Text to keep a copy."
        )

    def _on_submission_failure(self, error: str):
        self.btn_submit.config(state=tk.DISABLED if self.has_submitted else tk.NORMAL, text="Already Submitted" if self.has_submitted else "Submit Answer Sheet")
        self.btn_browse.config(state=tk.DISABLED if self.has_submitted else tk.NORMAL)
        self.btn_refresh_receipt.config(state=tk.NORMAL if self.sock else tk.DISABLED)
        messagebox.showerror("Submission Failed", f"Submission could not be completed:\n\n{error}")

    def _render_receipt(self, rec: dict):
        self.txt_receipt.config(state=tk.NORMAL)
        self.txt_receipt.delete("1.0", tk.END)
        self.txt_receipt.insert("1.0", self._receipt_text(rec))
        self.txt_receipt.config(state=tk.DISABLED)
        self.btn_save_receipt.config(state=tk.NORMAL)

    def _save_receipt(self):
        if not self.submission_record:
            messagebox.showinfo("No Receipt", "A server-confirmed submission receipt is not available yet.")
            return
        record = self.submission_record
        student = record.get("student_id", self.student_id.get().strip())
        exam = record.get("exam_id", self.current_exam_id)
        destination = filedialog.asksaveasfilename(
            title="Save Official Submission Receipt",
            initialfile=f"Receipt_{student}_{exam}.txt",
            defaultextension=".txt",
            filetypes=[("Text receipt", "*.txt"), ("All files", "*.*")]
        )
        if not destination:
            return
        try:
            with open(destination, "w", encoding="utf-8", newline="\n") as receipt_file:
                receipt_file.write(self._receipt_text(record))
            messagebox.showinfo("Receipt Saved", f"Your receipt was saved to:\n{destination}")
        except OSError as exc:
            messagebox.showerror("Could Not Save Receipt", str(exc))

    def _receipt_text(self, rec: dict) -> str:
        sub_utc = rec.get("submission_timestamp_utc", "N/A")
        return (
            "SECUREEXAM-LAN — OFFICIAL ANSWER-SHEET SUBMISSION RECEIPT\n"
            "========================================================\n"
            f"STATUS:              {rec.get('submission_status', 'SUBMITTED')}\n"
            f"SUBMISSION ID:       {rec.get('submission_id', 'N/A')}\n"
            f"STUDENT ID:          {rec.get('student_id', self.student_id.get())}\n"
            f"EXAMINATION:         {rec.get('exam_name') or self.current_exam_name} ({rec.get('exam_id') or self.current_exam_id})\n"
            f"SUBMISSION TIME:     {format_iso_timestamp(sub_utc)}\n"
            f"SUBMISSION TIME UTC: {sub_utc}\n"
            f"FILE:                {rec.get('original_filename', 'N/A')} ({rec.get('file_size', 0)} bytes)\n"
            f"SHA-256:             {rec.get('file_hash_sha256', 'N/A')}\n"
        )

    def _refresh_submission_status(self):
        if not self.sock:
            messagebox.showinfo("Not Connected", "Log in to the teacher's exam server before refreshing submission status.")
            return
        self.btn_refresh_receipt.config(state=tk.DISABLED, text="Checking…")
        threading.Thread(target=self._submission_status_worker, daemon=True).start()

    def _submission_status_worker(self):
        try:
            request = json.dumps({"exam_id": self.current_exam_id}, separators=(",", ":")).encode("utf-8")
            with self._socket_lock:
                send_frame(self.sock, SUBMISSION_STATUS_REQ, request)
                kind, flags, response = recv_frame(self.sock)
            if kind != SUBMISSION_STATUS_RESP or flags != 0:
                raise ValueError("The Python EX server returned an unexpected status response")
            result = json.loads(response.decode("utf-8"))
            if result.get("student_id") != self.student_id.get().strip() or result.get("exam_id") != self.current_exam_id:
                raise ValueError("The server status response does not match this student and examination")
            self.root.after(0, lambda value=result: self._on_submission_status(value))
        except Exception as exc:
            self.root.after(0, lambda error=str(exc): self._on_submission_status_error(error))

    def _on_submission_status(self, result: dict):
        record = result.get("submission")
        self.has_submitted = bool(result.get("has_submitted") and record)
        self.submission_record = record
        if self.has_submitted:
            self.lbl_sub_badge.config(text="Submitted ✓ (Locked)", style='Success.TLabel')
            self.btn_browse.config(state=tk.DISABLED)
            self.btn_submit.config(state=tk.DISABLED, text="Already Submitted")
            self._render_receipt(record)
        else:
            self.lbl_sub_badge.config(text="Pending (Not Submitted)", style='Pending.TLabel')
            self.btn_browse.config(state=tk.NORMAL)
            self.btn_submit.config(state=tk.DISABLED if not self.selected_file_path else tk.NORMAL, text="Submit Answer Sheet")
            self.txt_receipt.config(state=tk.NORMAL)
            self.txt_receipt.delete("1.0", tk.END)
            self.txt_receipt.config(state=tk.DISABLED)
            self.btn_save_receipt.config(state=tk.DISABLED)
        self.btn_refresh_receipt.config(state=tk.NORMAL, text="Refresh Status / Receipt")

    def _on_submission_status_error(self, error: str):
        self.btn_refresh_receipt.config(state=tk.NORMAL, text="Refresh Status / Receipt")
        messagebox.showerror("Status Refresh Failed", f"Could not retrieve submission status from the Python server:\n\n{error}")

    def _choose_teacher_certificate(self):
        path = filedialog.askopenfilename(title="Choose the certificate from your teacher", filetypes=[("Certificates", "*.pem *.crt"), ("All files", "*.*")])
        if path:
            self.teacher_certificate.set(path)

    def login(self):
        s_id = self.student_id.get().strip()
        pwd = self.password.get()
        if not s_id or not pwd:
            messagebox.showwarning("Missing details", "Enter your student ID and password.")
            return
        host = self.host.get().strip()
        try:
            port = self.port.get()
            if not host or not 1 <= port <= 65535:
                raise ValueError
        except (ValueError, tk.TclError):
            messagebox.showwarning("Invalid connection details", "Enter the teacher's address and a port from 1 to 65535.")
            return
        certificate = self.teacher_certificate.get() or None

        self.btn_login.config(state=tk.DISABLED)
        self.lbl_login_status.config(text="Verifying the teacher’s server…")
        threading.Thread(target=self._login_worker, args=(host, port, certificate, s_id, pwd), daemon=True).start()

    def _login_worker(self, host, port, certificate, s_id, password):
        sock = None
        try:
            context = ssl.create_default_context(cafile=certificate)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            with socket.create_connection((host, port), timeout=10) as raw:
                sock = context.wrap_socket(raw, server_hostname=host)

            # 1. HELLO
            send_frame(sock, HELLO, b"{}")
            hello_type, hello_flags, _ = recv_frame(sock)
            if hello_type != HELLO or hello_flags != 0:
                raise ValueError("Teacher server did not recognize the EX protocol")

            # 2. AUTH
            auth_payload = json.dumps({
                "student_id": s_id,
                "password": password
            }, separators=(",", ":")).encode("utf-8")
            send_frame(sock, AUTH, auth_payload)

            kind, flags, response = recv_frame(sock)
            if kind != AUTH or flags != 0:
                raise ValueError("Unexpected response to login")

            auth_result = json.loads(response.decode("utf-8"))
            if not auth_result.get("accepted"):
                raise PermissionError(auth_result.get("message", "Login denied"))

            self.current_exam_id = auth_result.get("exam_id", "EXAM_MAIN")
            self.current_exam_name = auth_result.get("exam_name", "SecureExam Final Examination")
            prior_sub = auth_result.get("submission")
            self.has_submitted = bool(auth_result.get("has_submitted"))
            sock.settimeout(4 * 60 * 60)

            # 3. PAPER
            kind, flags, encrypted_payload = recv_frame(sock)
            if kind != PAPER or flags != 1 or len(encrypted_payload) < 28:
                raise ValueError("The server did not send a valid encrypted paper")

            actual = hashlib.sha256(encrypted_payload).hexdigest()
            send_frame(sock, PAPER_ACK, json.dumps({"student_id": s_id, "paper_hash": actual}, separators=(",", ":")).encode())

            self.root.after(0, lambda: self.lbl_login_status.config(
                text="Encrypted paper received. Waiting for the teacher to release its key…"
            ))

            # 4. KEY_RELEASE
            kind, flags, release_payload = recv_frame(sock)
            if kind != KEY_RELEASE or flags != 0:
                raise ValueError("Teacher server did not release the paper key")

            key_hex = json.loads(release_payload.decode("utf-8"))["hex_key"]
            key = bytes.fromhex(key_hex)
            iv = encrypted_payload[:12]
            tag = encrypted_payload[12:28]
            ciphertext = encrypted_payload[28:]

            # Decrypt PDF with AES-128-GCM
            pdf_bytes = AESGCM(key).decrypt(iv, ciphertext + tag, None)
            if not pdf_bytes.startswith(b"%PDF-"):
                raise ValueError("Decrypted data is not a valid PDF")

            # 5. READY
            kind, flags, _ = recv_frame(sock)
            if kind != READY or flags != 0:
                raise ValueError("Teacher server did not confirm READY session")

            # Save decrypted question paper locally
            with tempfile.NamedTemporaryFile(prefix="SecureExam_", suffix=".pdf", delete=False) as pdf_file:
                pdf_path = pdf_file.name
                pdf_file.write(pdf_bytes)

            self.sock = sock
            self.pdf_path = pdf_path

            self.root.after(0, lambda: self._on_login_ready(prior_sub))
        except Exception as exc:
            if sock is not None:
                sock.close()
            self.root.after(0, lambda err=str(exc): self._login_failed(err))

    def _on_login_ready(self, prior_sub: Optional[dict]):
        s_id = self.student_id.get().strip()
        self.lbl_login_status.config(text="Authenticated. Active examination session connected.")
        self.lbl_exam_name.config(text=f"Exam: {self.current_exam_name} ({self.current_exam_id})")
        self.lbl_student_id_info.config(text=f"Student Identity: {s_id}")
        self.btn_open_paper.config(state=tk.NORMAL)
        self.btn_refresh_receipt.config(state=tk.NORMAL)

        if self.has_submitted and prior_sub:
            self.submission_record = prior_sub
            self.lbl_sub_badge.config(text="Submitted ✓ (Locked)", style='Success.TLabel')
            self.btn_browse.config(state=tk.DISABLED)
            self.btn_submit.config(state=tk.DISABLED, text="Already Submitted")
            self._render_receipt(prior_sub)
        else:
            self.lbl_sub_badge.config(text="Pending (Not Submitted)", style='Pending.TLabel')
            self.btn_browse.config(state=tk.NORMAL)
            self.btn_submit.config(state=tk.DISABLED, text="Submit Answer Sheet")
            self.btn_save_receipt.config(state=tk.DISABLED)

        # Automatically open paper on first successful login
        self._open_decrypted_pdf()

    def _open_decrypted_pdf(self):
        if self.pdf_path and os.path.exists(self.pdf_path):
            try:
                os.startfile(self.pdf_path)
            except Exception as e:
                messagebox.showerror("Error Opening PDF", f"Could not launch default PDF viewer: {e}")

    def _login_failed(self, error: str):
        self.lbl_login_status.config(text=error)
        self.btn_login.config(state=tk.NORMAL)
        messagebox.showerror("Login Failed", error)


def launch_gui(host="127.0.0.1", port=8085, student_id="", certificate=""):
    root = tk.Tk()
    app = StudentApp(root)
    app.host.set(host)
    app.port.set(port)
    app.student_id.set(student_id)
    app.teacher_certificate.set(certificate)
    root.mainloop()


if __name__ == "__main__":
    launch_gui()
