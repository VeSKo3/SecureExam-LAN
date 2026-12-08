"""
SecureExam-LAN: Graphical User Interface for Teachers
Features:
- Folder Selection & Ingestion with Recursive PDF Discovery & Status
- Exam Metadata & Academic Parameter Configuration
- Grounding & Syllabus Coverage Verification
- Interactive Question Review, Editing, and Single-Question Regeneration
- Source Evidence Inspector
- Finalize & Export VIT-Style PDF and Metadata JSON
"""
import os
import sys
import json
import csv
import sqlite3
import threading
import hashlib
import uuid
import tempfile
import datetime
import shutil
from typing import Optional, Dict, Any, List
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog

from config import (
    DEFAULT_EXAM_CONFIG, DEFAULT_COURSE_OUTCOMES, SUBJECT_PRESETS,
    ASSESSMENT_TYPE_CONFIGS, DEFAULT_ASSESSMENT_TYPE,
    OUTPUT_DIR, ASSETS_DIR, BLOOM_LEVELS
)
from pdf_processor import PDFProcessor, PDFDocumentStatus
from retriever import BM25Retriever
from generator import QuestionGenerator
from exam_security import create_tls_identity, make_password_verifier, public_certificate, server_tls_context
from generator import DIFFICULTY_LEVELS, normalize_difficulty, student_facing_paper
from paper_sets import assign_set_ids, topics_by_question
from validator import PaperValidator
from renderer_pdf import VITPaperPDFRenderer
from session_storage import delete_managed_session
from session_pdf_view import SessionPdfView

import network_protocol
from common.database import SubmissionDB
from common.submission_files import student_submission_folder


DESK = "#e8dece"
PANEL = "#f4eddf"
PAPER = "#fffaf0"
INK = "#28251f"
MUTED_INK = "#625b4e"
RULE = "#b6a488"
BRASS = "#d5bd8b"
GREEN = "#24483d"
GREEN_HOVER = "#335c4e"
GREEN_PRESSED = "#18362c"
SUCCESS = "#256044"
WARNING = "#81500f"
ERROR = "#982f28"
INFO = "#2b586c"


class SecureExamGUI:
    """Main Application Window for SecureExam-LAN."""

    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("SecureExam-LAN — VIT Question Paper Generator")
        self.root.geometry("1100x820")
        self.root.minsize(980, 520)

        # State Variables
        self.processor = PDFProcessor()
        self.retriever: BM25Retriever = BM25Retriever([])
        self.generator = QuestionGenerator(self.retriever)
        self.reference_folder = tk.StringVar(value="")
        self.discovered_statuses = []
        self.active_paper_data = None
        self._paper_job_running = False
        self.roster_accounts = {}
        self._roster_import_running = False
        self.selected_q_index = -1
        self.python_server = None
        self.server_status_var = tk.StringVar(value="Stopped")
        self._pending_key_rows = {}
        self._pending_key_status = {}
        self._visible_submissions = {}
        # Each app launch starts with no active exam session. Reopening the most
        # recently used folder made the previous exam's submissions look like
        # submissions for the new run. A persistent session is selected only
        # when papers are assigned during this launch.
        self.current_session_dir = None
        self.current_exam_id = None
        self.current_session_id = None
        self._selected_explorer_record = None
        self._selected_explorer_file = None
        self._close_student_notes = None
        self._preview_data_dir = tempfile.mkdtemp(prefix="secureexam-preview-")
        self.db = SubmissionDB(os.path.join(self._preview_data_dir, "secureexam.db"))

        # Setup Theme and Styles
        self._setup_styles()

        masthead = ttk.Frame(self.root, style='Masthead.TFrame', padding=(18, 9))
        masthead.pack(fill=tk.X)
        ttk.Label(masthead, text="SecureExam-LAN", style='Masthead.TLabel').pack(side=tk.LEFT)
        ttk.Label(masthead, text="Teacher Workstation", style='MastheadDetail.TLabel').pack(side=tk.LEFT, padx=(16, 0))
        ttk.Separator(self.root, style='Masthead.TSeparator').pack(fill=tk.X)

        # Build Notebook Tabs
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=12, pady=8)

        self._tab_shells = {}
        self._tab_canvases = {}
        self.tab_materials = self._scrollable_tab('materials', 'Reference Material')
        self.tab_config = self._scrollable_tab('config', 'Exam Configuration')
        self.tab_review = self._scrollable_tab('review', 'Question Review & Export')
        self.tab_network = self._scrollable_tab('network', 'Exam Network')
        self.tab_submissions = self._scrollable_tab('submissions', 'Student Submissions')
        self.tab_earlier_sessions = self._scrollable_tab('earlier_sessions', 'Earlier Sessions')
        self.root.bind('<MouseWheel>', self._scroll_current_tab, add=True)

        # Initialize Tabs
        self._init_materials_tab()
        self._init_config_tab()
        self._init_review_tab()
        self._init_network_tab()
        self._init_submissions_tab()
        self._init_earlier_sessions_tab()

        # Bottom Status Bar
        self.status_var = tk.StringVar(value="Ready. Select reference materials to begin.")
        status_bar = ttk.Label(self.root, textvariable=self.status_var, style='Status.TLabel', anchor=tk.W, padding=(12, 5))
        status_bar.pack(side=tk.BOTTOM, fill=tk.X, before=self.notebook)

    def _scrollable_tab(self, key, title):
        shell = ttk.Frame(self.notebook)
        canvas = tk.Canvas(shell, background=PANEL, highlightthickness=0, yscrollincrement=24)
        vertical = ttk.Scrollbar(shell, orient=tk.VERTICAL, command=canvas.yview)
        horizontal = ttk.Scrollbar(shell, orient=tk.HORIZONTAL, command=canvas.xview)
        canvas.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        vertical.pack(side=tk.RIGHT, fill=tk.Y)
        horizontal.pack(side=tk.BOTTOM, fill=tk.X)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        content = ttk.Frame(canvas, padding=10)
        window = canvas.create_window(0, 0, anchor=tk.NW, window=content)

        def update_size(event=None):
            width = max(canvas.winfo_width(), content.winfo_reqwidth())
            height = max(canvas.winfo_height(), content.winfo_reqheight())
            canvas.itemconfigure(window, width=width, height=height)
            canvas.configure(scrollregion=(0, 0, width, height))

        canvas.bind('<Configure>', update_size)
        content.bind('<Configure>', update_size)
        self._tab_shells[key] = shell
        self._tab_canvases[key] = canvas
        self.notebook.add(shell, text=title)
        return content

    def _scroll_current_tab(self, event):
        selected = self.notebook.select()
        shell = next((item for item in self._tab_shells.values() if str(item) == selected), None)
        if shell is None:
            return
        widget = event.widget
        while widget is not None and widget is not shell:
            if widget is getattr(self, "history_student_canvas", None):
                widget.yview_scroll(-3 if event.delta > 0 else 3, "units")
                return "break"
            # Nested scroll areas and text editors keep their own wheel behavior.
            if isinstance(widget, (tk.Canvas, tk.Text, tk.Listbox, ttk.Treeview)):
                if widget not in self._tab_canvases.values():
                    return
            widget = widget.master
        if widget is shell:
            canvas = next(canvas for key, canvas in self._tab_canvases.items()
                          if self._tab_shells[key] is shell)
            canvas.yview_scroll(-3 if event.delta > 0 else 3, 'units')

    def _setup_styles(self):
        style = ttk.Style(self.root)
        style.theme_use('clam')
        self.root.configure(background=DESK)
        style.configure('.', background=PANEL, foreground=INK, font=('Segoe UI', 9))
        style.configure('Masthead.TFrame', background=GREEN)
        style.configure('Masthead.TLabel', background=GREEN, foreground=PAPER, font=('Georgia', 18, 'bold'))
        style.configure('MastheadDetail.TLabel', background=GREEN, foreground=BRASS, font=('Segoe UI', 10))
        style.configure('Masthead.TSeparator', background=BRASS)
        style.configure('Heading.TLabel', foreground=GREEN, font=('Georgia', 13, 'bold'))
        style.configure('SubHeading.TLabel', foreground=GREEN, font=('Segoe UI', 9, 'bold'))
        style.configure('Status.TLabel', background=DESK, foreground=MUTED_INK)
        style.configure('TLabelframe', bordercolor=RULE, lightcolor=PANEL, darkcolor=PANEL)
        style.configure('TLabelframe.Label', foreground=GREEN, font=('Georgia', 10, 'bold'))

        style.configure('TNotebook', background=DESK, bordercolor=RULE, lightcolor=PANEL, darkcolor=PANEL)
        style.configure('TNotebook.Tab', background=DESK, bordercolor=RULE, padding=(11, 6), font=('Segoe UI', 9, 'bold'))
        style.map('TNotebook.Tab',
                  background=[('selected', GREEN), ('active', BRASS)],
                  foreground=[('selected', PAPER), ('active', INK)])

        style.configure('TButton', background=PAPER, bordercolor=RULE, lightcolor=PAPER, darkcolor=RULE, padding=(7, 3))
        style.map('TButton',
                  background=[('disabled', PANEL), ('pressed', DESK), ('active', BRASS)],
                  foreground=[('disabled', MUTED_INK)],
                  bordercolor=[('focus', GREEN)])
        style.configure('Action.TButton', background=GREEN, foreground=PAPER, bordercolor=GREEN,
                        lightcolor=GREEN, darkcolor=GREEN_PRESSED, font=('Segoe UI', 9, 'bold'))
        style.map('Action.TButton',
                  background=[('disabled', DESK), ('pressed', GREEN_PRESSED), ('active', GREEN_HOVER)],
                  foreground=[('disabled', MUTED_INK)],
                  bordercolor=[('disabled', RULE), ('focus', BRASS)])

        for field_style in ('TEntry', 'TCombobox', 'TSpinbox'):
            style.configure(field_style, fieldbackground=PAPER, bordercolor=RULE, insertcolor=INK,
                            lightcolor=PANEL, darkcolor=PANEL)
            style.map(field_style,
                      fieldbackground=[('disabled', DESK), ('readonly', PAPER)],
                      bordercolor=[('focus', GREEN)])
        style.configure('Treeview', background=PAPER, fieldbackground=PAPER, bordercolor=RULE, rowheight=23)
        style.configure('Treeview.Heading', background=DESK, foreground=GREEN, font=('Segoe UI', 9, 'bold'))
        style.map('Treeview', background=[('selected', GREEN)], foreground=[('selected', PAPER)])
        style.map('Treeview.Heading', background=[('active', BRASS)])
        for orientation in ('Horizontal', 'Vertical'):
            scrollbar = f'{orientation}.TScrollbar'
            style.configure(scrollbar, background=DESK, troughcolor=PANEL, bordercolor=RULE,
                            lightcolor=DESK, darkcolor=DESK, arrowcolor=GREEN)
            style.map(scrollbar, background=[('pressed', RULE), ('active', BRASS)])

        for widget_class in ('Text', 'Listbox'):
            for option, value in (
                ('background', PAPER), ('foreground', INK), ('selectBackground', GREEN),
                ('selectForeground', PAPER), ('highlightBackground', RULE), ('highlightColor', GREEN),
                ('highlightThickness', 1), ('borderWidth', 0), ('relief', 'flat'),
            ):
                self.root.option_add(f'*{widget_class}.{option}', value, 'widgetDefault')
        self.root.option_add('*Text.insertBackground', INK, 'widgetDefault')
        self.root.option_add('*Text.padX', 6, 'widgetDefault')
        self.root.option_add('*Text.padY', 4, 'widgetDefault')
        self.root.option_add('*TCombobox*Listbox.background', PAPER, 'widgetDefault')
        self.root.option_add('*TCombobox*Listbox.foreground', INK, 'widgetDefault')

    # =========================================================================
    # TAB 1: REFERENCE MATERIALS & PDF INGESTION
    # =========================================================================
    def _init_materials_tab(self):
        # Header banner
        header = ttk.Label(
            self.tab_materials,
            text="Step 1: Select Subject Reference Materials Folder",
            style='Heading.TLabel'
        )
        header.pack(anchor=tk.W, pady=(0, 6))

        desc = ttk.Label(
            self.tab_materials,
            text="Select a directory containing course textbook chapters, unit PDFs, or lecture slides. "
                 "The system recursively extracts text, chunks pages, and indexes them locally.",
            wraplength=1000
        )
        desc.pack(anchor=tk.W, pady=(0, 10))

        # Folder Selection Frame
        f_frame = ttk.LabelFrame(self.tab_materials, text=" Folder Location ", padding=10)
        f_frame.pack(fill=tk.X, pady=(0, 10))

        entry = ttk.Entry(f_frame, textvariable=self.reference_folder, font=('Segoe UI', 9))
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))

        btn_browse = ttk.Button(f_frame, text="Browse Folder...", command=self._browse_reference_folder)
        btn_browse.pack(side=tk.LEFT, padx=(0, 6))

        btn_scan = ttk.Button(f_frame, text="Scan & Ingest PDFs", style='Action.TButton', command=self._scan_and_ingest_pdfs)
        btn_scan.pack(side=tk.LEFT)

        # Summary Badges Frame
        self.badge_frame = ttk.Frame(self.tab_materials)
        self.badge_frame.pack(fill=tk.X, pady=(0, 8))

        self.lbl_discovered = ttk.Label(self.badge_frame, text="Discovered: 0", font=('Segoe UI', 9, 'bold'))
        self.lbl_discovered.pack(side=tk.LEFT, padx=12)

        self.lbl_success = ttk.Label(self.badge_frame, text="Processed: 0", foreground=SUCCESS, font=('Segoe UI', 9, 'bold'))
        self.lbl_success.pack(side=tk.LEFT, padx=12)

        self.lbl_failed = ttk.Label(self.badge_frame, text="Failed: 0", foreground=ERROR, font=('Segoe UI', 9, 'bold'))
        self.lbl_failed.pack(side=tk.LEFT, padx=12)

        self.lbl_chunks = ttk.Label(self.badge_frame, text="Total Chunks: 0", foreground=INFO, font=('Segoe UI', 9, 'bold'))
        self.lbl_chunks.pack(side=tk.LEFT, padx=12)

        # Table of Discovered Files
        table_frame = ttk.LabelFrame(self.tab_materials, text=" Ingested Document Manifest ", padding=6)
        table_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 10))

        columns = ("filename", "rel_path", "status", "pages", "chunks", "errors")
        self.doc_tree = ttk.Treeview(table_frame, columns=columns, show="headings", selectmode="browse")
        self.doc_tree.heading("filename", text="Filename")
        self.doc_tree.heading("rel_path", text="Relative Path")
        self.doc_tree.heading("status", text="Status")
        self.doc_tree.heading("pages", text="Pages")
        self.doc_tree.heading("chunks", text="Chunks")
        self.doc_tree.heading("errors", text="Notes / Errors")

        self.doc_tree.column("filename", width=220)
        self.doc_tree.column("rel_path", width=220)
        self.doc_tree.column("status", width=110, anchor=tk.CENTER)
        self.doc_tree.column("pages", width=60, anchor=tk.CENTER)
        self.doc_tree.column("chunks", width=60, anchor=tk.CENTER)
        self.doc_tree.column("errors", width=340)

        tree_scroll = ttk.Scrollbar(table_frame, orient=tk.VERTICAL, command=self.doc_tree.yview)
        self.doc_tree.configure(yscrollcommand=tree_scroll.set)
        self.doc_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        tree_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        self.doc_tree.bind("<<TreeviewSelect>>", self._on_doc_selected)

        # Chunk Preview Box with independent scrollbar
        preview_frame = ttk.LabelFrame(self.tab_materials, text=" Extracted Content Preview ", padding=6)
        preview_frame.pack(fill=tk.BOTH, expand=False, pady=(0, 6))

        preview_scroll = ttk.Scrollbar(preview_frame, orient=tk.VERTICAL)
        preview_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        self.txt_chunk_preview = tk.Text(
            preview_frame,
            height=10,
            font=('Consolas', 9),
            wrap=tk.WORD,
            yscrollcommand=preview_scroll.set
        )
        self.txt_chunk_preview.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        preview_scroll.config(command=self.txt_chunk_preview.yview)

        # Set initial unprocessed state
        self._set_preview_content("Select or ingest a reference document above to preview its extracted text chunks.")

    def _set_preview_content(self, text: str):
        """Helper to safely replace preview content without leaving stale text."""
        self.txt_chunk_preview.delete("1.0", tk.END)
        self.txt_chunk_preview.insert(tk.END, text)

    def _browse_reference_folder(self):
        folder = filedialog.askdirectory(title="Select Reference Materials Folder")
        if folder:
            self.reference_folder.set(folder)
            self._scan_and_ingest_pdfs()

    def _scan_and_ingest_pdfs(self):
        folder = self.reference_folder.get().strip()
        if not folder or not os.path.exists(folder):
            messagebox.showwarning("Invalid Folder", "Please select a valid folder containing PDF reference materials.")
            return

        self.status_var.set(f"Scanning '{folder}' for reference PDFs and PowerPoint slides...")
        # Update preview to loading state
        self._set_preview_content(f"Loading and extracting text chunks from '{folder}'...")

        def run_ingestion():
            res = self.processor.process_folder(folder)
            self.discovered_statuses = res["statuses"]
            # Build Retriever Index
            self.retriever = BM25Retriever(res["chunks"])
            self.generator.retriever = self.retriever

            # Update UI on main thread
            self.root.after(0, lambda: self._update_ingestion_ui(res))

        threading.Thread(target=run_ingestion, daemon=True).start()

    def _update_ingestion_ui(self, res: dict):
        self.lbl_discovered.config(text=f"Discovered: {res['total_discovered']}")
        self.lbl_success.config(text=f"Processed: {res['success_count']}")
        self.lbl_failed.config(text=f"Failed: {res['failed_count']}")
        self.lbl_chunks.config(text=f"Total Chunks: {len(res['chunks'])}")

        # Ensure retriever and statuses are updated with the result
        self.retriever = BM25Retriever(res.get("chunks", []))
        self.generator.retriever = self.retriever
        self.discovered_statuses = res.get("statuses", [])

        for row in self.doc_tree.get_children():
            self.doc_tree.delete(row)

        for s in res["statuses"]:
            self.doc_tree.insert(
                "",
                tk.END,
                values=(
                    s.filename,
                    s.rel_path,
                    s.status,
                    s.page_count,
                    s.chunk_count,
                    s.error_message or ""
                )
            )

        self.status_var.set(
            f"Ingestion complete: {res['success_count']} of {res['total_discovered']} documents indexed "
            f"({len(res['chunks'])} chunks available)."
        )

        children = self.doc_tree.get_children()
        if children:
            self.doc_tree.selection_set(children[0])
            self._on_doc_selected()
        else:
            self._set_preview_content("No documents found in the selected folder.")

    def _on_doc_selected(self, event=None):
        selected = self.doc_tree.selection()
        if not selected:
            self._set_preview_content("No document selected.")
            return
        item = self.doc_tree.item(selected[0])
        values = item.get("values", [])
        if not values:
            self._set_preview_content("No document selected.")
            return

        filename = values[0]
        rel_path = values[1] if len(values) > 1 else ""
        status = values[2] if len(values) > 2 else ""
        error_msg = values[5] if len(values) > 5 else ""

        # Handle Failed / Error state
        if status == "Failed" or (error_msg and error_msg.strip()):
            self._set_preview_content(
                f"[Error Processing Document]\nFilename: {filename}\nStatus: {status}\nError Details: {error_msg or 'Failed to extract text from document.'}"
            )
            return

        # Find actual extracted chunks matching this document (match by filename or rel_path)
        matching_chunks = [
            c for c in getattr(self.retriever, "chunks", [])
            if c.doc_name == filename or (rel_path and getattr(c, "rel_path", None) == rel_path)
        ]

        if not matching_chunks:
            self._set_preview_content(
                f"[No Chunks Extracted]\nFilename: {filename}\nStatus: {status}\nNo text chunks could be extracted from this document."
            )
            return

        # Display first few actual extracted text chunks in their original order with chunk numbers
        max_preview_chunks = 5
        preview_sections = []
        for idx, chunk in enumerate(matching_chunks[:max_preview_chunks], start=1):
            page_info = f"Page {chunk.page_num}" if getattr(chunk, "page_num", None) is not None else "Page N/A"
            tokens_info = f"{chunk.token_count} words" if getattr(chunk, "token_count", None) else ""
            meta_header = f"=== Chunk {idx} of {len(matching_chunks)} [{page_info}" + (f" | {tokens_info}] ===" if tokens_info else "] ===")
            preview_sections.append(f"{meta_header}\n{chunk.text.strip()}\n")

        if len(matching_chunks) > max_preview_chunks:
            preview_sections.append(f"... and {len(matching_chunks) - max_preview_chunks} more chunk(s) indexed.")

        self._set_preview_content("\n".join(preview_sections))

    # =========================================================================
    # TAB 2: EXAM METADATA & ACADEMIC CONFIGURATION
    # =========================================================================
    def _init_config_tab(self):
        container = ttk.Frame(self.tab_config)
        container.pack(fill=tk.BOTH, expand=True)

        # Left Column: Exam Details & Difficulty Configuration
        left_col = ttk.LabelFrame(container, text=" Institutional & Exam Metadata ", padding=10)
        left_col.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 6))

        # Right Column: Academic & Syllabus Configuration
        right_col = ttk.LabelFrame(container, text=" Academic & Syllabus Parameters ", padding=10)
        right_col.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=(6, 0))

        # Fields setup
        self.meta_fields = {}
        fields_def = [
            ("Institution", "institution", DEFAULT_EXAM_CONFIG["institution"]),
            ("School Name", "school", DEFAULT_EXAM_CONFIG["school"]),
            ("Assessment Type", "assessment_type", DEFAULT_EXAM_CONFIG["assessment_type"]),
            ("Semester", "semester", DEFAULT_EXAM_CONFIG["semester"]),
            ("Programme & Branch", "programme_branch", DEFAULT_EXAM_CONFIG["programme_branch"]),
            ("Course Code", "course_code", DEFAULT_EXAM_CONFIG["course_code"]),
            ("Course Name", "course_name", DEFAULT_EXAM_CONFIG["course_name"]),
            ("Faculty Name(s)", "faculty_name", DEFAULT_EXAM_CONFIG["faculty_name"]),
            ("Class Number(s)", "class_number", DEFAULT_EXAM_CONFIG["class_number"]),
            ("Exam Date & Time", "exam_date", DEFAULT_EXAM_CONFIG["exam_date"]),
            ("Duration (Minutes)", "duration_minutes", str(DEFAULT_EXAM_CONFIG["duration_minutes"])),
            ("Maximum Marks", "max_marks", str(DEFAULT_EXAM_CONFIG["max_marks"])),
            ("Slot", "slot", DEFAULT_EXAM_CONFIG["slot"]),
            ("Session", "session", DEFAULT_EXAM_CONFIG["session"]),
        ]

        curr_row = 0
        for i, (label_text, key, def_val) in enumerate(fields_def):
            lbl = ttk.Label(left_col, text=f"{label_text}:")
            lbl.grid(row=curr_row, column=0, sticky=tk.W, pady=3, padx=(0, 6))
            var = tk.StringVar(value=def_val)
            if key == "assessment_type":
                self.var_assessment_type_key = tk.StringVar(value=DEFAULT_EXAM_CONFIG.get("assessment_type_key", "CAT2"))
                combo_assessment = ttk.Combobox(
                    left_col,
                    textvariable=self.var_assessment_type_key,
                    values=["CAT1", "CAT2", "FAT", "Quiz", "Case Study", "Custom"],
                    state="readonly",
                    font=('Segoe UI', 9)
                )
                combo_assessment.grid(row=curr_row, column=1, sticky=tk.EW, pady=3)
                combo_assessment.bind("<<ComboboxSelected>>", self._on_assessment_type_selected)
                self.assessment_type_combo = combo_assessment
            else:
                ent = ttk.Entry(left_col, textvariable=var, font=('Segoe UI', 9))
                ent.grid(row=curr_row, column=1, sticky=tk.EW, pady=3)
                if key == "max_marks":
                    var.trace_add("write", lambda *args: self._on_marks_or_q_count_changed())
            self.meta_fields[key] = var
            curr_row += 1

        # Centralized Difficulty Configuration inside Exam Metadata
        diff_frame = ttk.LabelFrame(left_col, text=" Difficulty Distribution ", padding=8)
        diff_frame.grid(row=curr_row, column=0, columnspan=2, sticky=tk.EW, pady=(8, 4))
        curr_row += 1

        ttk.Label(diff_frame, text="Easy:").grid(row=0, column=0, sticky=tk.W, padx=(0, 4), pady=2)
        self.var_diff_easy = tk.StringVar(value=str(DEFAULT_EXAM_CONFIG["difficulty_distribution"]["Easy"]))
        ent_easy = ttk.Entry(diff_frame, textvariable=self.var_diff_easy, width=5)
        ent_easy.grid(row=0, column=1, sticky=tk.W, padx=(0, 10), pady=2)

        ttk.Label(diff_frame, text="Medium:").grid(row=0, column=2, sticky=tk.W, padx=(0, 4), pady=2)
        self.var_diff_med = tk.StringVar(value=str(DEFAULT_EXAM_CONFIG["difficulty_distribution"]["Medium"]))
        ent_med = ttk.Entry(diff_frame, textvariable=self.var_diff_med, width=5)
        ent_med.grid(row=0, column=3, sticky=tk.W, padx=(0, 10), pady=2)

        ttk.Label(diff_frame, text="HOT:").grid(row=0, column=4, sticky=tk.W, padx=(0, 4), pady=2)
        self.var_diff_hot = tk.StringVar(value=str(DEFAULT_EXAM_CONFIG["difficulty_distribution"]["Higher Order Thinking (HOT)"]))
        ent_hot = ttk.Entry(diff_frame, textvariable=self.var_diff_hot, width=5)
        ent_hot.grid(row=0, column=5, sticky=tk.W, pady=2)

        for v in (self.var_diff_easy, self.var_diff_med, self.var_diff_hot):
            v.trace_add("write", lambda *args: self._on_difficulty_input_changed())

        # Status and preset-indicator label
        self.lbl_diff_status = ttk.Label(diff_frame, text="Preset defaults active", font=('Segoe UI', 8, 'italic'))
        self.lbl_diff_status.grid(row=1, column=0, columnspan=6, sticky=tk.W, pady=(4, 0))

        # Explicit Per-Question Marks Distribution Frame
        marks_dist_frame = ttk.Frame(left_col)
        marks_dist_frame.grid(row=curr_row, column=0, columnspan=2, sticky=tk.EW, pady=(2, 2))
        curr_row += 1

        ttk.Label(marks_dist_frame, text="Per-Question Marks:").pack(side=tk.LEFT, padx=(0, 6))
        self.var_per_question_marks = tk.StringVar(value="")
        self.ent_per_q_marks = ttk.Entry(marks_dist_frame, textvariable=self.var_per_question_marks, font=('Segoe UI', 9))
        self.ent_per_q_marks.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.var_per_question_marks.trace_add("write", lambda *args: self._on_per_question_marks_changed())

        self.lbl_marks_dist_info = ttk.Label(left_col, text="", font=('Segoe UI', 8, 'italic'), foreground=MUTED_INK)
        self.lbl_marks_dist_info.grid(row=curr_row, column=0, columnspan=2, sticky=tk.W, pady=(0, 2))
        curr_row += 1

        left_col.columnconfigure(1, weight=1)

        # Right Column Setup
        ttk.Label(right_col, text="Subject Preset:").grid(row=0, column=0, sticky=tk.W, pady=3)
        self.preset_combo = ttk.Combobox(right_col, values=list(SUBJECT_PRESETS.keys()) + ["Custom"], state="readonly")
        self.preset_combo.set("Computer Networks")
        self.preset_combo.grid(row=0, column=1, sticky=tk.EW, pady=3)
        self.preset_combo.bind("<<ComboboxSelected>>", self._on_preset_selected)

        ttk.Label(right_col, text="Number of Questions:").grid(row=1, column=0, sticky=tk.W, pady=3)
        self.var_num_q = tk.StringVar(value=str(DEFAULT_EXAM_CONFIG["num_questions"]))
        self.ent_num_q = ttk.Entry(right_col, textvariable=self.var_num_q)
        self.ent_num_q.grid(row=1, column=1, sticky=tk.EW, pady=3)
        self.var_num_q.trace_add("write", lambda *args: self._on_marks_or_q_count_changed())

        ttk.Label(right_col, text="Question Types:").grid(row=2, column=0, sticky=tk.W, pady=3)
        self.var_q_type = tk.StringVar(value="Analytical & Problem Solving")
        q_type_combo = ttk.Combobox(
            right_col,
            textvariable=self.var_q_type,
            values=["Analytical & Problem Solving", "Conceptual", "Numerical", "Case-Based", "Coding / Programming", "Mixed Comprehensive"],
            state="readonly"
        )
        q_type_combo.grid(row=2, column=1, sticky=tk.EW, pady=3)
        q_type_combo.bind("<<ComboboxSelected>>", self._on_question_type_changed)

        ttk.Label(right_col, text="Programming Language:").grid(row=3, column=0, sticky=tk.W, pady=3)
        self.var_q_language = tk.StringVar(value="Python 3")
        self.q_language_combo = ttk.Combobox(
            right_col, textvariable=self.var_q_language,
            values=["Python 3", "C++17", "Java 17", "C11"], state="readonly"
        )
        self.q_language_combo.grid(row=3, column=1, sticky=tk.EW, pady=3)
        self._on_question_type_changed()

        ttk.Label(right_col, text="Number of Paper Sets:").grid(row=4, column=0, sticky=tk.W, pady=3)
        self.var_sets = tk.StringVar(value="1")
        ttk.Entry(right_col, textvariable=self.var_sets).grid(row=4, column=1, sticky=tk.EW, pady=3)

        self.var_answer_key = tk.BooleanVar(value=True)
        chk_key = ttk.Checkbutton(right_col, text="Generate Step-by-Step Answer Key", variable=self.var_answer_key)
        chk_key.grid(row=5, column=0, columnspan=2, sticky=tk.W, pady=4)

        topic_header = ttk.Frame(right_col)
        topic_header.grid(row=6, column=0, columnspan=2, sticky=tk.EW, pady=(8, 2))
        ttk.Label(topic_header, text="Topics by question range", style='SubHeading.TLabel').pack(side=tk.LEFT)
        ttk.Button(topic_header, text="Add Topic Group", command=self._add_topic_group).pack(side=tk.RIGHT)
        topic_area = ttk.Frame(right_col)
        topic_area.grid(row=7, column=0, columnspan=2, sticky=tk.NSEW, pady=(0, 6))
        topic_canvas = tk.Canvas(topic_area, height=170, background=PANEL, highlightthickness=0)
        topic_scroll = ttk.Scrollbar(topic_area, orient=tk.VERTICAL, command=topic_canvas.yview)
        topic_canvas.configure(yscrollcommand=topic_scroll.set)
        topic_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        topic_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.topic_groups_frame = ttk.Frame(topic_canvas)
        topic_window = topic_canvas.create_window(0, 0, anchor=tk.NW, window=self.topic_groups_frame)
        topic_canvas.bind("<Configure>", lambda event: topic_canvas.itemconfigure(topic_window, width=event.width))
        self.topic_groups_frame.bind("<Configure>", lambda _event: topic_canvas.configure(scrollregion=topic_canvas.bbox("all")))
        self.topic_groups = []
        self._add_topic_group(f"[1-{self.var_num_q.get()}]", "OSI and TCP/IP Reference Architectures")

        right_col.columnconfigure(1, weight=1)
        right_col.rowconfigure(7, weight=1)

        # Button to Verify Topic Coverage in Ingested Material
        coverage_btn_frame = ttk.Frame(right_col)
        coverage_btn_frame.grid(row=8, column=0, columnspan=2, sticky=tk.EW, pady=4)

        btn_check_cov = ttk.Button(coverage_btn_frame, text="Verify Topic Grounding in PDFs", command=self._verify_grounding)
        btn_check_cov.pack(side=tk.LEFT, padx=(0, 8))

        btn_generate = ttk.Button(
            coverage_btn_frame,
            text="Generate Exam Questions",
            style='Action.TButton',
            command=self._start_generation
        )
        btn_generate.pack(side=tk.RIGHT)

        self.lbl_coverage_result = ttk.Label(right_col, text="", font=('Segoe UI', 8, 'italic'))
        self.lbl_coverage_result.grid(row=9, column=0, columnspan=2, sticky=tk.W, pady=2)

        # Initialize assessment type and marks helper display
        self._update_marks_dist_display()
        self._validate_and_update_diff_status()

    def _on_assessment_type_selected(self, event=None):
        selected_key = self.var_assessment_type_key.get()
        if selected_key not in ASSESSMENT_TYPE_CONFIGS:
            return
        preset = ASSESSMENT_TYPE_CONFIGS[selected_key]
        self.meta_fields["assessment_type"].set(preset["assessment_type"])
        self.meta_fields["max_marks"].set(str(preset["max_marks"]))
        self.meta_fields["duration_minutes"].set(str(preset["duration_minutes"]))
        self.var_num_q.set(str(preset["num_questions"]))

        dist = preset["difficulty_distribution"]
        self.var_diff_easy.set(str(dist.get("Easy", 0)))
        self.var_diff_med.set(str(dist.get("Medium", 0)))
        self.var_diff_hot.set(str(dist.get("Higher Order Thinking (HOT)", 0)))

        self._update_marks_dist_display()
        self._validate_and_update_diff_status(preset_matched=True)

    def _on_marks_or_q_count_changed(self):
        self._update_marks_dist_display()
        self._validate_and_update_diff_status()

    def _on_difficulty_input_changed(self):
        self._validate_and_update_diff_status()

    def _on_per_question_marks_changed(self):
        self._update_marks_dist_display()

    def _update_marks_dist_display(self):
        try:
            num_q = int(self.var_num_q.get().strip())
            max_m = int(self.meta_fields["max_marks"].get().strip())
        except (ValueError, KeyError, AttributeError):
            if hasattr(self, "lbl_marks_dist_info"):
                self.lbl_marks_dist_info.config(text="", foreground=MUTED_INK)
            return

        if num_q <= 0 or max_m <= 0:
            if hasattr(self, "lbl_marks_dist_info"):
                self.lbl_marks_dist_info.config(text="Marks and question count must be positive numbers.", foreground=ERROR)
            return

        custom_text = self.var_per_question_marks.get().strip()
        if custom_text:
            parts = [p.strip() for p in custom_text.split(",") if p.strip()]
            valid = True
            parsed_marks = []
            for p in parts:
                try:
                    val = int(p)
                    if val <= 0:
                        valid = False
                        break
                    parsed_marks.append(val)
                except ValueError:
                    valid = False
                    break
            if not valid or len(parsed_marks) != num_q:
                self.lbl_marks_dist_info.config(
                    text=f"Custom marks count ({len(parsed_marks)}) must equal total questions ({num_q}).",
                    foreground=ERROR
                )
            elif sum(parsed_marks) != max_m:
                self.lbl_marks_dist_info.config(
                    text=f"Sum of explicit marks ({sum(parsed_marks)}) does not equal Max Marks ({max_m}).",
                    foreground=ERROR
                )
            else:
                self.lbl_marks_dist_info.config(
                    text=f"Explicit marks: {parsed_marks} (Total: {sum(parsed_marks)})",
                    foreground=SUCCESS
                )
        else:
            base_m = max_m // num_q
            rem = max_m % num_q
            if rem == 0:
                self.lbl_marks_dist_info.config(
                    text=f"Even distribution: {num_q} questions x {base_m} marks each = {max_m} marks.",
                    foreground=SUCCESS
                )
            else:
                dist_preview = [base_m + (rem if i == num_q else 0) for i in range(1, num_q + 1)]
                self.lbl_marks_dist_info.config(
                    text=f"Distributed marks: {dist_preview} = {max_m} marks. (Or enter comma-separated list)",
                    foreground=MUTED_INK
                )

    def _validate_and_update_diff_status(self, preset_matched: Optional[bool] = None):
        if not hasattr(self, "lbl_diff_status"):
            return
        try:
            easy = int(self.var_diff_easy.get().strip())
            med = int(self.var_diff_med.get().strip())
            hot = int(self.var_diff_hot.get().strip())
            num_q = int(self.var_num_q.get().strip())
        except ValueError:
            self.lbl_diff_status.config(
                text="Please enter valid positive numbers for question counts and difficulties.",
                foreground=ERROR
            )
            return

        if easy < 0 or med < 0 or hot < 0:
            self.lbl_diff_status.config(
                text="Difficulty counts cannot be negative.",
                foreground=ERROR
            )
            return

        total_diff = easy + med + hot
        if total_diff != num_q:
            self.lbl_diff_status.config(
                text=f"Sum of difficulty counts ({total_diff}) != total questions ({num_q}).",
                foreground=ERROR
            )
            return

        # Check if matches current assessment preset
        curr_key = self.var_assessment_type_key.get()
        preset = ASSESSMENT_TYPE_CONFIGS.get(curr_key)
        is_preset = False
        if preset:
            p_dist = preset["difficulty_distribution"]
            if (
                p_dist.get("Easy", 0) == easy
                and p_dist.get("Medium", 0) == med
                and p_dist.get("Higher Order Thinking (HOT)", 0) == hot
                and preset.get("num_questions") == num_q
            ):
                is_preset = True

        if is_preset:
            self.lbl_diff_status.config(
                text=f"Total: {total_diff}/{num_q} · Preset defaults active ({curr_key})",
                foreground=SUCCESS
            )
        else:
            self.lbl_diff_status.config(
                text=f"Total: {total_diff}/{num_q} · User-modified distribution",
                foreground=INFO
            )

    def _on_question_type_changed(self, event=None):
        state = "readonly" if self.var_q_type.get() == "Coding / Programming" else "disabled"
        self.q_language_combo.configure(state=state)

    def _on_preset_selected(self, event):
        selected = self.preset_combo.get()
        if selected in SUBJECT_PRESETS:
            preset = SUBJECT_PRESETS[selected]
            self.meta_fields["course_code"].set(preset["course_code"])
            self.meta_fields["course_name"].set(preset["course_name"])
            self.meta_fields["school"].set(preset["school"])

            suggested_topics = {
                "Physics": "Newton’s laws, kinematics, work and energy",
                "Computer Networks": "OSI and TCP/IP reference architectures",
                "Database Systems": "Relational schemas, normalization and indexing",
            }
            if selected in suggested_topics:
                for frame, _, _ in self.topic_groups:
                    frame.destroy()
                self.topic_groups.clear()
                self._add_topic_group(f"[1-{self.var_num_q.get()}]", suggested_topics[selected])

    def _add_topic_group(self, question_range="", topic=""):
        frame = ttk.Frame(self.topic_groups_frame, padding=(3, 4))
        frame.pack(fill=tk.X)
        frame.columnconfigure(0, weight=1)
        ttk.Label(frame, text="Question range (e.g. [1-4,9,10])").grid(row=0, column=0, sticky=tk.W)
        range_field = ttk.Entry(frame)
        range_field.insert(0, question_range)
        range_field.grid(row=1, column=0, sticky=tk.EW)
        ttk.Label(frame, text="Topics").grid(row=2, column=0, sticky=tk.W, pady=(3, 0))
        topic_field = tk.Text(frame, height=2, width=32, wrap=tk.WORD, font=("Segoe UI", 9))
        topic_field.insert("1.0", topic)
        topic_field.grid(row=3, column=0, columnspan=2, sticky=tk.EW)
        group = (frame, range_field, topic_field)

        def remove():
            self.topic_groups.remove(group)
            frame.destroy()

        ttk.Button(frame, text="Remove", command=remove).grid(row=1, column=1, padx=(5, 0))
        self.topic_groups.append(group)

    def _configured_topics(self, count):
        groups = [(entry.get(), topic.get("1.0", "end-1c")) for _, entry, topic in self.topic_groups]
        return topics_by_question(groups, count)

    def _verify_grounding(self):
        try:
            topics = list(dict.fromkeys(self._configured_topics(int(self.var_num_q.get()))))
        except ValueError as exc:
            messagebox.showerror("Question Topics", str(exc))
            return

        res = self.retriever.check_topic_coverage(topics)
        score_pct = int(res["coverage_score"] * 100)

        msg = f"Coverage Score: {score_pct}%\nSupported Topics: {len(res['supported_topics'])}\nMissing Topics: {len(res['missing_topics'])}"
        if res["warnings"]:
            msg += "\n\nWarnings:\n" + "\n".join(res["warnings"])
            messagebox.showwarning("Grounding Assessment", msg)
        else:
            messagebox.showinfo("Grounding Assessment", msg + "\n\nAll syllabus topics are grounded in reference materials!")

        self.lbl_coverage_result.config(
            text=f"Grounding Coverage: {score_pct}% ({len(res['supported_topics'])}/{len(topics)} topics supported)",
            foreground=SUCCESS if score_pct >= 80 else ERROR
        )

    def _collect_config(self) -> dict:
        config = {k: v.get().strip() for k, v in self.meta_fields.items()}
        try:
            config["duration_minutes"] = int(config.get("duration_minutes", 90))
        except ValueError:
            config["duration_minutes"] = 90

        try:
            config["max_marks"] = int(config.get("max_marks", 50))
        except ValueError:
            config["max_marks"] = 50

        try:
            config["num_questions"] = int(self.var_num_q.get().strip())
        except ValueError:
            config["num_questions"] = 5

        try:
            config["paper_sets"] = int(self.var_sets.get().strip())
        except ValueError:
            config["paper_sets"] = 1

        config["generate_answer_key"] = self.var_answer_key.get()
        config["question_type"] = self.var_q_type.get()
        config["programming_language"] = self.var_q_language.get()

        # Assessment Type Key
        config["assessment_type_key"] = getattr(self, "var_assessment_type_key", tk.StringVar(value="CAT2")).get()

        # Centralized Difficulty Distribution
        try:
            easy = int(self.var_diff_easy.get().strip())
        except (ValueError, AttributeError):
            easy = 0
        try:
            med = int(self.var_diff_med.get().strip())
        except (ValueError, AttributeError):
            med = 0
        try:
            hot = int(self.var_diff_hot.get().strip())
        except (ValueError, AttributeError):
            hot = 0

        config["difficulty_distribution"] = {
            "Easy": easy,
            "Medium": med,
            "Higher Order Thinking (HOT)": hot
        }

        # Explicit Per-Question Marks if specified
        custom_marks_str = getattr(self, "var_per_question_marks", tk.StringVar(value="")).get().strip()
        if custom_marks_str:
            parts = [p.strip() for p in custom_marks_str.split(",") if p.strip()]
            parsed_marks = []
            for p in parts:
                try:
                    val = int(p)
                    parsed_marks.append(val)
                except ValueError:
                    pass
            if len(parsed_marks) == config["num_questions"]:
                config["per_question_marks"] = parsed_marks

        return config

    def _start_generation(self):
        if self._paper_job_running or self.python_server:
            messagebox.showinfo("Exam in Progress", "Wait for paper preparation to finish and stop the exam server before generating a new paper.")
            return
        config = self._collect_config()

        # Validate configuration inputs
        is_valid, errors = PaperValidator.validate_config(config)
        if not is_valid:
            messagebox.showerror("Configuration Error", "\n".join(errors))
            return

        try:
            topics = self._configured_topics(config["num_questions"])
        except ValueError as exc:
            messagebox.showerror("Question Topics", str(exc))
            return

        # Check Grounding Warnings Proactively
        cov = self.retriever.check_topic_coverage(list(dict.fromkeys(topics)))
        if cov["missing_topics"]:
            warn_msg = (
                f"The following {len(cov['missing_topics'])} topic(s) were not found in the selected PDFs:\n- "
                + "\n- ".join(cov["missing_topics"])
                + "\n\nDo you want to proceed anyway?"
            )
            if not messagebox.askyesno("Uncovered Topics Warning", warn_msg):
                return

        # Switch to Review Tab
        self.notebook.select(self._tab_shells['review'])
        self.btn_export.config(state=tk.DISABLED)
        self.status_var.set("Generating exam paper from retrieved material...")
        self._paper_job_running = True

        def run_gen():
            try:
                paper = self.generator.generate_full_paper(
                    config, topics,
                    progress_callback=lambda cur, tot, msg: self.status_var.set(f"[{cur}/{tot}] {msg}")
                )
                variants = self.generator.generate_paper_sets(paper, config["paper_sets"], self._report_set_progress)
            except Exception as exc:
                self.root.after(0, self._paper_job_failed, str(exc))
            else:
                self.root.after(0, self._on_generation_complete, paper, variants)

        threading.Thread(target=run_gen, daemon=True).start()

    def _report_set_progress(self, current, total):
        self.status_var.set(f"Preparing question version {current} of {total}…")

    def _paper_job_failed(self, error):
        self._paper_job_running = False
        if self.active_paper_data:
            self.btn_export.config(state=tk.NORMAL)
        self.status_var.set("Paper preparation did not finish.")
        messagebox.showerror("Paper Preparation Failed", error)

    def _on_generation_complete(self, paper: dict, variants):
        self._paper_job_running = False
        if not isinstance(paper, dict) or not paper.get("questions"):
            self.status_var.set("Question generation failed; no session was created.")
            messagebox.showerror("Generation Failed", "No valid question paper was returned. No session was created.")
            return
        previous_session_state = (self.current_session_dir, self.current_session_id, self.current_exam_id, self.db)
        try:
            session_dir = self._create_exam_session(paper.get("exam_config", {}))
            paper["session_id"] = self.current_session_id
            with open(os.path.join(session_dir, "question-paper.json"), "w", encoding="utf-8") as output:
                json.dump(paper, output, indent=2, ensure_ascii=False)
            self._create_session_paper_sets(session_dir, paper, variants)
        except Exception as exc:
            if self.current_session_dir and self.current_session_dir != previous_session_state[0] and os.path.isdir(self.current_session_dir):
                try:
                    shutil.rmtree(self.current_session_dir)
                except OSError:
                    pass
            self.current_session_dir, self.current_session_id, self.current_exam_id, self.db = previous_session_state
            messagebox.showerror("Session Creation Failed", f"The question paper was generated, but its session could not be created: {exc}")
            self.status_var.set("Paper generated, but session creation failed.")
            return
        self.active_paper_data = paper
        self._populate_review_ui()
        self.btn_export.config(state=tk.NORMAL)
        self._refresh_session_explorer(select_session_id=self.current_session_id)
        self.status_var.set(f"Paper generation complete. Session: {self._current_session_name()}. Review questions, edit if desired, and export PDF.")

    # =========================================================================
    # TAB 3: QUESTION REVIEW, EDITING, AND FINAL EXPORT
    # =========================================================================
    def _init_review_tab(self):
        # Top toolbar
        toolbar = ttk.Frame(self.tab_review)
        toolbar.pack(fill=tk.X, pady=(0, 6))

        self.lbl_paper_summary = ttk.Label(toolbar, text="No paper loaded.", font=('Segoe UI', 9, 'bold'))
        self.lbl_paper_summary.pack(side=tk.LEFT)

        self.lbl_marks_badge = ttk.Label(toolbar, text="Marks: 0 / 0", font=('Segoe UI', 9, 'bold'))
        self.lbl_marks_badge.pack(side=tk.LEFT, padx=20)

        self.btn_export = ttk.Button(
            toolbar,
            text="Finalize & Export VIT Paper",
            style='Action.TButton',
            state=tk.DISABLED,
            command=self._export_final_paper
        )
        self.btn_export.pack(side=tk.RIGHT)

        # Main Split: Left is Questions List, Right is Question Editor & Source Viewer
        split_frame = ttk.Frame(self.tab_review)
        split_frame.pack(fill=tk.BOTH, expand=True)

        # Left Frame: Questions Treeview
        left_frame = ttk.LabelFrame(split_frame, text=" Examination Questions ", padding=6)
        left_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 6))

        cols = ("q_no", "preview", "marks", "co", "bl", "difficulty", "source")
        self.q_tree = ttk.Treeview(left_frame, columns=cols, show="headings", selectmode="browse")
        self.q_tree.heading("q_no", text="Q#")
        self.q_tree.heading("preview", text="Question Context / Topic")
        self.q_tree.heading("marks", text="M")
        self.q_tree.heading("co", text="CO")
        self.q_tree.heading("bl", text="BL")
        self.q_tree.heading("difficulty", text="Difficulty")
        self.q_tree.heading("source", text="Source PDF")

        self.q_tree.column("q_no", width=35, anchor=tk.CENTER)
        self.q_tree.column("preview", width=240)
        self.q_tree.column("marks", width=35, anchor=tk.CENTER)
        self.q_tree.column("co", width=40, anchor=tk.CENTER)
        self.q_tree.column("bl", width=45, anchor=tk.CENTER)
        self.q_tree.column("difficulty", width=125, anchor=tk.CENTER)
        self.q_tree.column("source", width=140)

        q_scroll = ttk.Scrollbar(left_frame, orient=tk.VERTICAL, command=self.q_tree.yview)
        self.q_tree.configure(yscrollcommand=q_scroll.set)
        self.q_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        q_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        self.q_tree.bind("<<TreeviewSelect>>", self._on_question_selected)

        # Right Frame: Question Detail Editor & Source Inspector
        right_frame = ttk.LabelFrame(split_frame, text=" Question Editor & Source Grounding ", padding=8)
        right_frame.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=(6, 0))

        # Metadata edit row
        row1 = ttk.Frame(right_frame)
        row1.pack(fill=tk.X, pady=(0, 4))

        ttk.Label(row1, text="Q No:").pack(side=tk.LEFT)
        self.var_edit_qno = tk.StringVar()
        ttk.Entry(row1, textvariable=self.var_edit_qno, width=4).pack(side=tk.LEFT, padx=(2, 8))

        ttk.Label(row1, text="Marks:").pack(side=tk.LEFT)
        self.var_edit_marks = tk.StringVar()
        ttk.Entry(row1, textvariable=self.var_edit_marks, width=5).pack(side=tk.LEFT, padx=(2, 8))

        ttk.Label(row1, text="CO:").pack(side=tk.LEFT)
        self.var_edit_co = tk.StringVar()
        ttk.Entry(row1, textvariable=self.var_edit_co, width=6).pack(side=tk.LEFT, padx=(2, 8))

        ttk.Label(row1, text="BL:").pack(side=tk.LEFT)
        self.var_edit_bl = tk.StringVar()
        ttk.Entry(row1, textvariable=self.var_edit_bl, width=6).pack(side=tk.LEFT, padx=(2, 8))

        ttk.Label(row1, text="Difficulty:").pack(side=tk.LEFT)
        self.lbl_review_difficulty = ttk.Label(row1, text="", font=('Segoe UI', 9, 'bold'), foreground=INK)
        self.lbl_review_difficulty.pack(side=tk.LEFT, padx=(2, 8))

        btn_apply_edits = ttk.Button(row1, text="Save Changes", command=self._save_question_edits)
        btn_apply_edits.pack(side=tk.RIGHT)

        btn_regen_q = ttk.Button(row1, text="Regenerate This Q", command=self._regenerate_selected_q)
        btn_regen_q.pack(side=tk.RIGHT, padx=4)

        # Text editor
        ttk.Label(right_frame, text="Question Text:").pack(anchor=tk.W, pady=(4, 2))
        self.txt_edit_q = tk.Text(right_frame, height=9, font=('Segoe UI', 9), wrap=tk.WORD)
        self.txt_edit_q.pack(fill=tk.BOTH, expand=True, pady=(0, 4))

        # Source Grounding Inspector
        ttk.Label(right_frame, text="Source Grounding Evidence:").pack(anchor=tk.W, pady=(4, 2))
        self.txt_source_evidence = tk.Text(right_frame, height=5, font=('Consolas', 9), wrap=tk.WORD, bg=PAPER)
        self.txt_source_evidence.pack(fill=tk.BOTH, expand=True)

        # Export Actions Bottom Box
        actions_bar = ttk.Frame(self.tab_review)
        actions_bar.pack(fill=tk.X, pady=(6, 0))

        self.btn_open_pdf = ttk.Button(actions_bar, text="Open Generated PDF", state=tk.DISABLED, command=self._open_pdf)
        self.btn_open_pdf.pack(side=tk.LEFT, padx=(0, 6))

        self.btn_open_dir = ttk.Button(actions_bar, text="Open Output Folder", state=tk.DISABLED, command=self._open_output_dir)
        self.btn_open_dir.pack(side=tk.LEFT)

        self.last_pdf_path = None

    def _populate_review_ui(self):
        if not self.active_paper_data:
            return

        for row in self.q_tree.get_children():
            self.q_tree.delete(row)

        questions = self.active_paper_data.get("questions", [])
        total_m = sum(q.get("marks", 0) for q in questions)
        config_m = self.active_paper_data.get("exam_config", {}).get("max_marks", 50)

        self.lbl_paper_summary.config(
            text=f"Course: {self.active_paper_data.get('exam_config', {}).get('course_name', '')} | Questions: {len(questions)}"
        )
        self.lbl_marks_badge.config(
            text=f"Total Marks: {total_m} / {config_m}",
            foreground=SUCCESS if total_m == config_m else ERROR
        )

        for i, q in enumerate(questions):
            preview = q.get("text", "")[:45] + "..."
            self.q_tree.insert(
                "",
                tk.END,
                iid=str(i),
                values=(
                    q.get("q_no"),
                    preview,
                    q.get("marks"),
                    q.get("co"),
                    q.get("bl"),
                    normalize_difficulty(q.get("difficulty")) or "Needs review",
                    q.get("source_pdf", "N/A")
                )
            )

        if questions:
            self.q_tree.selection_set("0")
            self._load_question_into_editor(0)

    def _on_question_selected(self, event):
        selected = self.q_tree.selection()
        if not selected:
            return
        idx = int(selected[0])
        self._load_question_into_editor(idx)

    def _load_question_into_editor(self, idx: int):
        self.selected_q_index = idx
        if not self.active_paper_data or idx >= len(self.active_paper_data.get("questions", [])):
            return

        q = self.active_paper_data["questions"][idx]
        self.var_edit_qno.set(str(q.get("q_no", "")))
        self.var_edit_marks.set(str(q.get("marks", "")))
        self.var_edit_co.set(str(q.get("co", "")))
        self.var_edit_bl.set(str(q.get("bl", "")))
        self.lbl_review_difficulty.config(text=normalize_difficulty(q.get("difficulty")) or "Needs review")

        # Build full text including subquestions for editing
        full_text = q.get("text", "")
        if q.get("subquestions"):
            full_text += "\n\n"
            for sq in q["subquestions"]:
                full_text += f"{sq.get('sub_id')}) {sq.get('text')} ({sq.get('marks')} marks)\n"

        self.txt_edit_q.delete("1.0", tk.END)
        self.txt_edit_q.insert(tk.END, full_text.strip())

        # Show source evidence
        source_info = (
            f"Source Document : {q.get('source_pdf', 'N/A')}\n"
            f"Pages Reference : {q.get('source_pages', [])}\n\n"
            f"Evidence Excerpt:\n{q.get('source_snippet', 'Directly grounded in domain principles.')}"
        )
        coding_spec = q.get("coding_spec") or {}
        if coding_spec:
            source_info += (
                f"\n\nCoding requirements ({coding_spec.get('language', 'language unspecified')}):"
                f"\nInput: {coding_spec.get('input_format', 'Not specified')}"
                f"\nOutput: {coding_spec.get('output_format', 'Not specified')}"
                f"\nConstraints: {', '.join(coding_spec.get('constraints', [])) or 'Not specified'}"
            )
            for case_no, case in enumerate(coding_spec.get("sample_cases", []), 1):
                source_info += f"\nSample {case_no} input: {case.get('input', '')}\nSample {case_no} output: {case.get('output', '')}"
            if coding_spec.get("starter_code"):
                source_info += f"\nStarter code:\n{coding_spec['starter_code']}"
        self.txt_source_evidence.delete("1.0", tk.END)
        self.txt_source_evidence.insert(tk.END, source_info)

    def _save_question_edits(self):
        if self._paper_job_running:
            return
        if self.selected_q_index < 0 or not self.active_paper_data:
            return
        q = self.active_paper_data["questions"][self.selected_q_index]

        try:
            q["q_no"] = int(self.var_edit_qno.get().strip())
            q["marks"] = int(self.var_edit_marks.get().strip())
        except ValueError:
            messagebox.showerror("Invalid Input", "Question number and marks must be integers.")
            return

        q["co"] = self.var_edit_co.get().strip()
        q["bl"] = self.var_edit_bl.get().strip()
        q["text"] = self.txt_edit_q.get("1.0", tk.END).strip()

        self._save_active_session_paper()

        self._populate_review_ui()
        self.status_var.set(f"Question {q['q_no']} updated.")

    def _regenerate_selected_q(self):
        if self.selected_q_index < 0 or not self.active_paper_data or self._paper_job_running:
            return

        question_index = self.selected_q_index
        q = self.active_paper_data["questions"][question_index]
        q_no = q["q_no"]
        target_m = q["marks"]
        co = q["co"]
        bl = q["bl"]
        subject = self.active_paper_data["exam_config"].get("course_name", "Computer Networks")

        target_diff = normalize_difficulty(q.get("difficulty"))

        self.status_var.set(f"Regenerating Question {q_no} via model...")
        self._paper_job_running = True

        def run_single():
            try:
                new_q = self.generator.generate_single_question(
                    q_no=q_no,
                    topic=q.get("topic") or f"Topic for Q{q_no}",
                    target_marks=target_m,
                    co=co,
                    bl=bl,
                    question_type=q.get("question_type", "analytical"),
                    programming_language=(q.get("coding_spec") or {}).get(
                        "language", self.active_paper_data["exam_config"].get("programming_language", "Python 3")
                    ),
                    subject=subject,
                    target_difficulty=target_diff
                )
            except Exception as exc:
                self.root.after(0, self._paper_job_failed, str(exc))
            else:
                self.root.after(0, self._on_single_q_regenerated, question_index, new_q)

        threading.Thread(target=run_single, daemon=True).start()

    def _on_single_q_regenerated(self, question_index, new_q: dict):
        self._paper_job_running = False
        old_q = self.active_paper_data["questions"][question_index]
        new_q["topic"] = old_q.get("topic", "")
        new_q["difficulty"] = normalize_difficulty(new_q.get("difficulty")) or normalize_difficulty(old_q.get("difficulty"))
        self.active_paper_data["questions"][question_index] = new_q
        self._save_active_session_paper()
        self._populate_review_ui()
        self.status_var.set(f"Question {new_q['q_no']} successfully regenerated.")

    def _save_active_session_paper(self):
        if not self.active_paper_data or not self.current_session_dir:
            return
        path = os.path.join(self.current_session_dir, "question-paper.json")
        with open(path, "w", encoding="utf-8") as output:
            json.dump(self.active_paper_data, output, indent=2, ensure_ascii=False)

    def _export_final_paper(self):
        if not self.active_paper_data:
            return

        # Validate complete paper
        is_valid, errors, warnings = PaperValidator.validate_generated_paper(self.active_paper_data)
        if not is_valid:
            messagebox.showerror("Validation Error", "Cannot export paper:\n\n" + "\n".join(errors))
            return

        if warnings:
            if not messagebox.askyesno("Validation Warnings", "The following warnings were noted:\n\n" + "\n".join(warnings) + "\n\nProceed with export?"):
                return

        config = self.active_paper_data["exam_config"]
        subject_name = config.get("course_name", "Exam").replace(" ", "_").replace("&", "and")

        # Keep generated artifacts inside their owning session for safe cleanup.
        session_dir = self.current_session_dir
        if not session_dir or not os.path.isdir(session_dir):
            messagebox.showerror("No Session", "This paper is not attached to an active session.")
            return
        subject_dir = os.path.join(session_dir, "exports", subject_name)
        os.makedirs(subject_dir, exist_ok=True)

        set_num = 1
        pdf_path = os.path.join(subject_dir, f"Question_Paper_Set_{set_num}.pdf")
        json_path = os.path.join(subject_dir, f"Question_Paper_Set_{set_num}.json")
        sources_path = os.path.join(subject_dir, f"Question_Paper_Set_{set_num}_Sources.json")
        ans_key_path = os.path.join(subject_dir, f"Question_Paper_Set_{set_num}_Answer_Key.pdf")

        # 1. Render PDF using ReportLab VIT Renderer
        pdf_renderer = VITPaperPDFRenderer(pdf_path)
        pdf_renderer.render(self.active_paper_data)

        # 2. Render Answer Key if requested
        if config.get("generate_answer_key"):
            pdf_renderer.render_answer_key(self.active_paper_data, ans_key_path)

        # 3. Save Structured JSON Data
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(self.active_paper_data, f, indent=2)

        # 4. Save Sources & Grounding Metadata
        sources_data = [
            {
                "q_no": q.get("q_no"),
                "source_pdf": q.get("source_pdf"),
                "source_pages": q.get("source_pages"),
                "source_snippet": q.get("source_snippet")
            }
            for q in self.active_paper_data.get("questions", [])
        ]
        with open(sources_path, "w", encoding="utf-8") as f:
            json.dump(sources_data, f, indent=2)

        self.last_pdf_path = pdf_path
        self.btn_open_pdf.config(state=tk.NORMAL)
        self.btn_open_dir.config(state=tk.NORMAL)

        messagebox.showinfo(
            "Export Successful",
            f"VIT Examination Paper exported successfully to:\n\n{pdf_path}"
        )
        self.status_var.set(f"Exported: {pdf_path}")

    def _open_pdf(self):
        if self.last_pdf_path and os.path.exists(self.last_pdf_path):
            os.startfile(self.last_pdf_path)

    def _open_output_dir(self):
        if self.last_pdf_path:
            out_dir = os.path.dirname(self.last_pdf_path)
            if os.path.exists(out_dir):
                os.startfile(out_dir)

    # =========================================================================
    # TAB 5: EXAM NETWORK / CUSTOM TCP PROTOCOL
    # =========================================================================
    def _init_network_tab(self):
        ttk.Label(self.tab_network, text="SecureExam-LAN Exam Network", style='Heading.TLabel').pack(anchor=tk.W)
        ttk.Label(
            self.tab_network,
            text="Assign individual paper variants and student accounts. The Python EX server handles both "
                 "encrypted paper delivery and answer-sheet submissions over the custom 8-byte TCP protocol.",
            wraplength=940
        ).pack(anchor=tk.W, pady=(4, 6))

        # Server Control & Status Banner
        srv_frame = ttk.LabelFrame(self.tab_network, text=" Exam Server Controls (TCP Port 8085) ", padding=8)
        srv_frame.pack(fill=tk.X, pady=(0, 8))

        srv_top = ttk.Frame(srv_frame)
        srv_top.pack(fill=tk.X)

        self.lbl_net_server_status = ttk.Label(
            srv_top, textvariable=self.server_status_var, foreground=WARNING, font=('Segoe UI', 9, 'bold')
        )
        self.lbl_net_server_status.pack(side=tk.LEFT, padx=(0, 16))

        self.btn_net_start_server = ttk.Button(
            srv_top, text="Start Server", style='Action.TButton', command=self._launch_python_teacher_server
        )
        self.btn_net_start_server.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_net_stop_server = ttk.Button(
            srv_top, text="Stop Server", command=self._stop_python_teacher_server
        )
        self.btn_net_stop_server.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_net_restart_server = ttk.Button(
            srv_top, text="Restart Server", command=self._restart_python_teacher_server
        )
        self.btn_net_restart_server.pack(side=tk.LEFT)

        ttk.Button(srv_top, text="Create Certificate", command=self._create_server_certificate).pack(side=tk.RIGHT)
        ttk.Button(srv_top, text="Export Certificate", command=self._export_server_certificate).pack(side=tk.RIGHT, padx=5)
        self.session_folder_var = tk.StringVar(value="No active exam session")
        ttk.Label(srv_frame, textvariable=self.session_folder_var, foreground=MUTED_INK).pack(anchor=tk.W, pady=(4, 0))

        settings = ttk.Frame(self.tab_network)
        settings.pack(fill=tk.BOTH, expand=True, pady=(0, 6))
        canvas = tk.Canvas(settings, background=PANEL, highlightthickness=0, height=1, yscrollincrement=24)
        scroll = ttk.Scrollbar(settings, orient=tk.VERTICAL, command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        settings_body = ttk.Frame(canvas)
        window = canvas.create_window(0, 0, anchor=tk.NW, window=settings_body)
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(window, width=event.width))
        settings_body.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<MouseWheel>", lambda event: canvas.yview_scroll(-3 if event.delta > 0 else 3, "units"))

        # IP Access Control & Configuration Settings
        net_cfg_frame = ttk.LabelFrame(settings_body, text=" Network Configuration & IP Access Control ", padding=8)
        net_cfg_frame.pack(fill=tk.X, pady=(0, 8))

        # Top Bar: Mode Radio buttons, Import from File, Save Settings
        cfg_top_bar = ttk.Frame(net_cfg_frame)
        cfg_top_bar.pack(fill=tk.X, pady=(0, 6))

        self.var_ip_access_mode = tk.StringVar(value="allow_all")
        rb_all = ttk.Radiobutton(
            cfg_top_bar, text="Allow All IP Addresses", variable=self.var_ip_access_mode,
            value="allow_all", command=self._on_ip_mode_changed
        )
        rb_all.pack(side=tk.LEFT, padx=(0, 12))

        rb_whitelist = ttk.Radiobutton(
            cfg_top_bar, text="Allow Only Specified IP / CIDR Addresses", variable=self.var_ip_access_mode,
            value="whitelist", command=self._on_ip_mode_changed
        )
        rb_whitelist.pack(side=tk.LEFT, padx=(0, 16))

        self.lbl_net_unsaved = ttk.Label(cfg_top_bar, text="", font=('Segoe UI', 8, 'italic'), foreground=WARNING)
        self.lbl_net_unsaved.pack(side=tk.LEFT, padx=(0, 12))

        ttk.Button(cfg_top_bar, text="Import from File...", command=self._import_network_config_file).pack(side=tk.RIGHT, padx=(4, 0))
        ttk.Button(cfg_top_bar, text="Save Settings", command=self._save_network_config_clicked).pack(side=tk.RIGHT)

        # Allowed IP addresses management area
        ip_mgmt_frame = ttk.Frame(net_cfg_frame)
        ip_mgmt_frame.pack(fill=tk.X, pady=(2, 4))

        ttk.Label(ip_mgmt_frame, text="Add IP / CIDR:").pack(side=tk.LEFT, padx=(0, 6))
        self.var_ip_input = tk.StringVar()
        self.ent_ip_input = ttk.Entry(ip_mgmt_frame, textvariable=self.var_ip_input, width=28)
        self.ent_ip_input.pack(side=tk.LEFT, padx=(0, 6))
        self.ent_ip_input.bind("<Return>", lambda e: self._add_ip_entry())

        ttk.Button(ip_mgmt_frame, text="Add Address", command=self._add_ip_entry).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(ip_mgmt_frame, text="Remove Selected", command=self._remove_selected_ip).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(ip_mgmt_frame, text="Import CSV...", command=self._import_allowed_ips_csv).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(ip_mgmt_frame, text="Delete All IPs", command=self._clear_all_ips).pack(side=tk.LEFT)

        # Listbox for allowed IPs
        list_container = ttk.Frame(net_cfg_frame)
        list_container.pack(fill=tk.X, pady=(4, 2))

        self.lst_allowed_ips = tk.Listbox(list_container, height=3, font=('Consolas', 9), selectmode=tk.SINGLE)
        lst_scroll = ttk.Scrollbar(list_container, orient=tk.VERTICAL, command=self.lst_allowed_ips.yview)
        self.lst_allowed_ips.config(yscrollcommand=lst_scroll.set)
        self.lst_allowed_ips.pack(side=tk.LEFT, fill=tk.X, expand=True)
        lst_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        ttk.Label(
            net_cfg_frame,
            text="Enter IPv4 addresses or subnets, such as 192.168.1.50 or 192.168.1.0/24. "
                 "Saving rules disconnects students whose IP is no longer allowed.",
            font=('Segoe UI', 8), foreground=MUTED_INK, wraplength=940
        ).pack(anchor=tk.W, pady=(2, 0))

        # Student accounts / roster
        roster = ttk.LabelFrame(settings_body, text=" Student Accounts ", padding=8)
        roster.pack(fill=tk.X, pady=(0, 8))
        account_entry = ttk.Frame(roster)
        account_entry.pack(fill=tk.X, pady=(0, 5))
        ttk.Label(account_entry, text="Student ID:").pack(side=tk.LEFT, padx=(0, 5))
        self.var_account_id = tk.StringVar()
        ttk.Entry(account_entry, textvariable=self.var_account_id, width=20).pack(side=tk.LEFT, padx=(0, 10))
        ttk.Label(account_entry, text="Password:").pack(side=tk.LEFT, padx=(0, 5))
        self.var_account_password = tk.StringVar()
        ttk.Entry(account_entry, textvariable=self.var_account_password, width=20, show="•").pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(account_entry, text="Add Account", command=self._add_manual_student_account).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(account_entry, text="Import CSV...", command=self._import_student_accounts_csv).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(account_entry, text="Delete Selected Account", command=self._delete_selected_student_account).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(account_entry, text="Delete All Accounts", command=self._delete_all_student_accounts).pack(side=tk.LEFT)
        roster_view = ttk.Frame(roster)
        roster_view.pack(fill=tk.X)
        self.student_roster = ttk.Treeview(roster_view, columns=("student", "password", "set"), show="headings", height=4, selectmode="browse")
        for column, label in (("student", "Student ID"), ("password", "Password"), ("set", "Paper Set")):
            self.student_roster.heading(column, text=label)
        roster_scroll = ttk.Scrollbar(roster_view, orient=tk.VERTICAL, command=self.student_roster.yview)
        self.student_roster.configure(yscrollcommand=roster_scroll.set)
        roster_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.student_roster.pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Label(settings_body, text="CSV columns: student_id,password[,SET-n]. Leave the set out for automatic allocation.", foreground=MUTED_INK).pack(anchor=tk.W, pady=(0, 5))
        ttk.Button(settings_body, text="Assign Paper Sets & Save Accounts", command=self._assign_student_papers).pack(anchor=tk.W, pady=(0, 8))

        ttk.Label(settings_body, text="Protocol Activity", style="SubHeading.TLabel").pack(anchor=tk.W, pady=(3, 3))
        self.txt_net_log = tk.Text(settings_body, height=8, font=('Consolas', 9), state=tk.DISABLED, wrap=tk.WORD)
        self.txt_net_log.pack(fill=tk.X)

        key_frame = ttk.LabelFrame(self.tab_network, text=" Encrypted Papers Awaiting Teacher Key Release ", padding=6)
        key_frame.pack(side=tk.BOTTOM, fill=tk.X, before=settings)
        ttk.Label(
            key_frame,
            text="After a registered student signs in, the server sends the encrypted paper to that authenticated IP and waits here for your approval to release the key.",
            foreground=MUTED_INK, wraplength=900
        ).pack(anchor=tk.W, pady=(0, 4))
        key_cols = ("student_id", "ip_address", "exam", "connected_since")
        self.tree_pending_keys = ttk.Treeview(key_frame, columns=key_cols, show="headings", height=4, selectmode="extended")
        self.tree_pending_keys.heading("student_id", text="Student ID")
        self.tree_pending_keys.heading("ip_address", text="Registered Session IP")
        self.tree_pending_keys.heading("exam", text="Examination")
        self.tree_pending_keys.heading("connected_since", text="Waiting Since")
        self.tree_pending_keys.column("student_id", width=120, anchor=tk.CENTER)
        self.tree_pending_keys.column("ip_address", width=150, anchor=tk.CENTER)
        self.tree_pending_keys.column("exam", width=250, anchor=tk.W)
        self.tree_pending_keys.column("connected_since", width=180, anchor=tk.CENTER)
        self.tree_pending_keys.pack(fill=tk.X, expand=False)
        key_actions = ttk.Frame(key_frame)
        key_actions.pack(fill=tk.X, pady=(4, 0))
        ttk.Button(key_actions, text="Refresh Waiting Students", command=self._refresh_pending_key_releases).pack(side=tk.LEFT)
        ttk.Button(key_actions, text="Select All Students", command=self._select_all_pending_key_students).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(key_actions, text="Deselect All", command=self._deselect_all_pending_key_students).pack(side=tk.LEFT, padx=(6, 0))
        self.btn_release_paper_key = ttk.Button(
            key_actions, text="Distribute Key to Selected Students", style="Action.TButton",
            state=tk.DISABLED, command=self._release_selected_paper_key
        )
        self.btn_release_paper_key.pack(side=tk.RIGHT)
        self.tree_pending_keys.bind("<<TreeviewSelect>>", self._on_pending_key_selected)

        self.root.after(1000, self._poll_pending_key_releases)

        # Load persisted network settings
        self._load_network_config()
        self.root.protocol("WM_DELETE_WINDOW", self._on_window_close)

    def _base_student_data_dir(self):
        return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "teacher-data"))

    def _session_storage_dir(self):
        return os.path.join(self._base_student_data_dir(), "sessions")

    def _find_latest_exam_session_dir(self):
        sessions_dir = self._session_storage_dir()
        if not os.path.isdir(sessions_dir):
            return None
        candidates = [
            os.path.join(sessions_dir, name)
            for name in os.listdir(sessions_dir)
            if os.path.isfile(os.path.join(sessions_dir, name, "session.json"))
        ]
        return max(candidates, key=lambda path: os.path.basename(path)) if candidates else None

    @staticmethod
    def _load_session_exam_id(session_dir):
        if not session_dir:
            return None
        try:
            with open(os.path.join(session_dir, "session.json"), "r", encoding="utf-8") as source:
                return json.load(source).get("exam_id")
        except (OSError, ValueError, TypeError):
            return None

    def _student_data_dir(self):
        """Return the active exam's isolated data folder, or the legacy root before the first assignment."""
        return self.current_session_dir or self._base_student_data_dir()

    def _create_exam_session(self, config):
        """Create an isolated papers/submissions/database folder for a new exam run."""
        now = datetime.datetime.now().astimezone()

        def safe_part(value, fallback):
            value = "".join(ch for ch in str(value) if ch.isascii() and (ch.isalnum() or ch in "_-"))
            return value or fallback

        course = safe_part(config.get("course_code", "COURSE"), "COURSE")
        slot = safe_part(config.get("session", "SESSION"), "SESSION")
        run_id = uuid.uuid4().hex[:8]
        folder_name = f"{now.strftime('%Y%m%d_%H%M%S')}_{course}_{slot}_{run_id}"
        session_id = uuid.uuid4().hex
        exam_id = f"{course}_{slot}_{run_id}"
        session_name = f"Session - {now.strftime('%d %b %Y, %I:%M %p')}"
        session_dir = os.path.join(self._session_storage_dir(), folder_name)
        self.current_session_dir = session_dir
        self.current_exam_id = exam_id
        self.current_session_id = session_id
        os.makedirs(os.path.join(session_dir, "papers"), exist_ok=False)
        os.makedirs(os.path.join(session_dir, "sets"), exist_ok=True)
        os.makedirs(os.path.join(session_dir, "submissions"), exist_ok=True)

        session_info = {
            "session_folder": folder_name,
            "session_id": session_id,
            "session_name": session_name,
            "exam_id": exam_id,
            "created_at": now.isoformat(timespec="seconds"),
            "course_code": config.get("course_code", ""),
            "course_name": config.get("course_name", ""),
            "assessment_type": config.get("assessment_type", ""),
            "session": config.get("session", ""),
            "exam_date": config.get("exam_date", ""),
            "paper_sets": [],
        }
        with open(os.path.join(session_dir, "session.json"), "w", encoding="utf-8") as output:
            json.dump(session_info, output, indent=2, ensure_ascii=False)

        self.db = SubmissionDB(os.path.join(session_dir, "secureexam.db"))
        self.db.register_session(session_id, session_name, session_info["created_at"])
        self.db.register_exam(exam_id, config.get("course_name", "Exam"), config.get("course_code", ""), config.get("exam_date", ""), session_id)
        if hasattr(self, "session_folder_var"):
            self.session_folder_var.set(f"Session data: {os.path.relpath(session_dir, self._base_student_data_dir())}")
        return session_dir

    @staticmethod
    def _paper_digest(paper):
        return hashlib.sha256(json.dumps(paper, sort_keys=True).encode("utf-8")).hexdigest()

    def _create_session_paper_sets(self, session_dir, paper_data, variants):
        set_dir = os.path.join(session_dir, "sets")
        set_ids = []
        for index, variant in enumerate(variants):
            set_paper = student_facing_paper(variant)
            set_paper["session_id"] = paper_data["session_id"]
            set_id = f"SET-{index + 1}"
            set_paper["paper_set_id"] = set_id
            set_ids.append(set_id)
            with open(os.path.join(set_dir, f"{set_id}.json"), "w", encoding="utf-8") as output:
                json.dump(set_paper, output, ensure_ascii=False)
            VITPaperPDFRenderer(os.path.join(set_dir, f"{set_id}.pdf")).render(set_paper)
            if paper_data["exam_config"].get("generate_answer_key"):
                VITPaperPDFRenderer(os.path.join(set_dir, f"{set_id}.pdf")).render_answer_key(
                    set_paper, os.path.join(set_dir, f"{set_id}_Answer_Key.pdf")
                )
        manifest_path = os.path.join(session_dir, "session.json")
        with open(manifest_path, "r", encoding="utf-8") as source:
            manifest = json.load(source)
        manifest["paper_sets"] = set_ids
        manifest["paper_set_source"] = self._paper_digest(paper_data)
        with open(manifest_path, "w", encoding="utf-8") as output:
            json.dump(manifest, output, indent=2, ensure_ascii=False)

    def _assign_student_papers(self):
        if self._roster_import_running:
            messagebox.showinfo("Roster Import", "Wait for the CSV import to finish.")
            return
        if self._paper_job_running:
            return
        if self.python_server:
            messagebox.showwarning(
                "Stop the current server first",
                "Stop the Python EX server before creating a new exam session. This keeps connected students on the correct session data."
            )
            return
        if not self.active_paper_data:
            messagebox.showwarning("No paper", "Generate a paper first, then assign it to students.")
            return
        try:
            set_count = max(1, int(self.active_paper_data.get("exam_config", {}).get("paper_sets", 1)))
        except (TypeError, ValueError):
            set_count = 1
        students = [dict(account) for account in self.roster_accounts.values()]
        if not students:
            messagebox.showwarning("No Accounts", "Add or import at least one student account.")
            return
        ids = [entry["student_id"] for entry in students]
        set_ids = [f"SET-{number}" for number in range(1, set_count + 1)]
        for account in students:
            if account.get("requested_set") and account["requested_set"] not in set_ids:
                messagebox.showerror("Invalid Paper Set", f"Choose a configured paper set for {account['student_id']}.")
                return
        data_dir = self.current_session_dir
        if not data_dir or not os.path.isdir(data_dir):
            messagebox.showerror("No Session", "Generate a question paper first to create its examination session.")
            return
        paper = json.loads(json.dumps(self.active_paper_data))
        try:
            roster_path = os.path.join(data_dir, "students.json")
            previous = {}
            if os.path.isfile(roster_path):
                with open(roster_path, encoding="utf-8") as source:
                    previous = {entry["student_id"]: entry.get("paper_set_id") for entry in json.load(source)}
                previous = {student_id: value for student_id, value in previous.items() if value in set_ids}
            assignments = assign_set_ids(ids, set_ids, previous)
            for student in students:
                if student.get("requested_set"):
                    assignments[student["student_id"]] = student["requested_set"]
            ordered = sorted(ids)
            if set_count > 1 and any(student.get("requested_set") for student in students):
                if any(assignments[left] == assignments[right] for left, right in zip(ordered, ordered[1:])):
                    raise ValueError("A manually selected set would give adjacent roll numbers the same paper. Remove the manual set choice.")
            with open(os.path.join(data_dir, "session.json"), encoding="utf-8") as source:
                manifest = json.load(source)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            messagebox.showerror("Assignment Failed", str(exc))
            return

        if manifest.get("paper_set_source") != self._paper_digest(paper) or any(
            not os.path.isfile(os.path.join(data_dir, "sets", f"{set_id}{extension}"))
            for set_id in set_ids for extension in (".pdf", ".json")
        ):
            self._paper_job_running = True
            self.status_var.set("Preparing sets from the edited paper…")

            def prepare():
                try:
                    variants = self.generator.generate_paper_sets(paper, set_count, self._report_set_progress)
                except Exception as exc:
                    self.root.after(0, self._paper_job_failed, str(exc))
                else:
                    self.root.after(0, finish, variants)

            def finish(variants):
                self._paper_job_running = False
                try:
                    self._create_session_paper_sets(data_dir, paper, variants)
                except Exception as exc:
                    self._paper_job_failed(str(exc))
                    return
                self._save_paper_assignments(data_dir, paper["exam_config"], students, assignments)

            threading.Thread(target=prepare, daemon=True).start()
            return
        self._save_paper_assignments(data_dir, paper["exam_config"], students, assignments)

    def _save_paper_assignments(self, data_dir, cfg, students, assignments):
        try:
            self._write_paper_assignments(data_dir, cfg, students, assignments)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            messagebox.showerror("Assignment Failed", f"Could not save paper assignments: {exc}")
            return
        for student_id, set_id in assignments.items():
            account = self.roster_accounts.get(student_id.casefold())
            if account is not None:
                account["paper_set_id"] = set_id
        self._refresh_account_table()
        self.exam_filter_var.set("All Examinations")
        self._refresh_submissions_view()
        self._network_log(f"Saved {len(students)} student accounts and paper assignments")
        self.status_var.set(f"Assigned {len(students)} students to {len(set(assignments.values()))} paper sets.")
        messagebox.showinfo("Assignments Ready", self.status_var.get())

    def _write_paper_assignments(self, data_dir, cfg, students, assignments):
        papers_dir = os.path.join(data_dir, "papers")
        sets_dir = os.path.join(data_dir, "sets")
        roster_path = os.path.join(data_dir, "students.json")
        saved_accounts = {}
        if os.path.isfile(roster_path):
            with open(roster_path, encoding="utf-8") as source:
                saved_accounts = {account["student_id"]: account for account in json.load(source)}
        exam_name = cfg.get("course_name", "SecureExam Final Examination")
        course_code = cfg.get("course_code", "BCSE308L")
        exam_date = cfg.get("exam_date", "")
        exam_id = self.current_exam_id or f"{course_code}_{cfg.get('session', 'MAIN')}".replace(" ", "_")
        self.db.register_exam(exam_id, exam_name, course_code, exam_date, self.current_session_id or "")

        payload = []
        for student in students:
            student_id = student["student_id"]
            set_id = assignments[student_id]
            with open(os.path.join(sets_dir, f"{set_id}.json"), encoding="utf-8") as source:
                paper = json.load(source)
            paper["assigned_student_id"] = student_id
            paper["exam_id"] = exam_id
            with open(os.path.join(papers_dir, f"{student_id}.json"), "w", encoding="utf-8") as output:
                json.dump(paper, output, ensure_ascii=False)
            shutil.copyfile(os.path.join(sets_dir, f"{set_id}.pdf"), os.path.join(papers_dir, f"{student_id}.pdf"))
            student_submission_folder(os.path.join(data_dir, "submissions"), student_id).mkdir(parents=True, exist_ok=True)
            self.db.register_student(student_id)
            account = {key: student[key] for key in ("student_id", "password_verifier", "password_sha256") if key in student}
            upgraded = saved_accounts.get(student_id, {}).get("password_verifier")
            if upgraded and "password_verifier" not in account:
                account.pop("password_sha256", None)
                account["password_verifier"] = upgraded
            account["paper_set_id"] = set_id
            payload.append(account)

        with open(roster_path + ".tmp", "w", encoding="utf-8") as output:
            json.dump(payload, output, indent=2)
        os.replace(roster_path + ".tmp", roster_path)

    def _get_network_config_path(self):
        """Path to persisted network configuration."""
        data_dir = self._base_student_data_dir()
        os.makedirs(data_dir, exist_ok=True)
        return os.path.join(data_dir, "network_config.json")

    def _load_network_config(self):
        """Loads network settings and updates the GUI."""
        cfg_path = self._get_network_config_path()
        allow_all = True
        allowed_ips = []
        if os.path.exists(cfg_path):
            try:
                with open(cfg_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        allow_all = bool(data.get("allow_all_ips", True))
                        raw_ips = data.get("allowed_ips", [])
                        if isinstance(raw_ips, list):
                            allowed_ips = [str(x).strip() for x in raw_ips if str(x).strip()]
            except Exception as exc:
                self._network_log(f"[Config] Error loading network_config.json: {exc}")

        self.var_ip_access_mode.set("allow_all" if allow_all else "whitelist")
        self.lst_allowed_ips.delete(0, tk.END)
        for ip in allowed_ips:
            if self._validate_ip_entry(ip)[0]:
                self.lst_allowed_ips.insert(tk.END, ip)
            else:
                self._network_log(f"[Config] Ignored unsupported IPv4 entry: {ip}")
        self._on_ip_mode_changed()
        if hasattr(self, "lbl_net_unsaved"):
            self.lbl_net_unsaved.config(text="")

    def _save_network_config(self, show_msg: bool = False):
        """Persists network settings to JSON and applies them to the active server."""
        cfg_path = self._get_network_config_path()
        allow_all = (self.var_ip_access_mode.get() == "allow_all")
        allowed_ips = list(self.lst_allowed_ips.get(0, tk.END))

        data = {
            "allow_all_ips": allow_all,
            "allowed_ips": allowed_ips,
            "updated_at": datetime.datetime.now().isoformat()
        }
        try:
            with open(cfg_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            if hasattr(self, "lbl_net_unsaved"):
                self.lbl_net_unsaved.config(text="")
            # Apply to active server instance if running
            if self.python_server:
                self.python_server.set_ip_access_control(allowed_ips, allow_all)
            if show_msg:
                messagebox.showinfo("Settings Saved", "Network configuration saved and applied successfully.")
        except Exception as exc:
            messagebox.showerror("Save Error", f"Could not save network configuration: {exc}")

    def _save_network_config_clicked(self):
        self._save_network_config(show_msg=True)

    def _mark_network_unsaved(self):
        if hasattr(self, "lbl_net_unsaved"):
            self.lbl_net_unsaved.config(text="* Unsaved changes (click Save Settings)")

    def _on_ip_mode_changed(self):
        mode = self.var_ip_access_mode.get()
        state = tk.NORMAL if mode == "whitelist" else tk.DISABLED
        self.ent_ip_input.config(state=state)
        self._mark_network_unsaved()

    @staticmethod
    def _validate_ip_entry(entry: str) -> tuple[bool, str]:
        """Validate an IPv4 address or subnet accepted by the exam server."""
        entry = entry.strip()
        if not entry:
            return False, "Address cannot be empty."
        # Disallow unsafe characters or whitespace
        if any(c in entry for c in ";&|`$><(){}[]*?'\"\\"):
            return False, "Address contains invalid or disallowed characters."
        import ipaddress
        try:
            # strict=False allows e.g. 192.168.1.10/24 which canonicalizes or masks properly
            ipaddress.IPv4Network(entry, strict=False)
            return True, ""
        except ValueError as e:
            return False, f"Invalid IPv4 address or subnet: {e}"

    def _add_ip_entry(self):
        val = self.var_ip_input.get().strip()
        is_valid, err = self._validate_ip_entry(val)
        if not is_valid:
            messagebox.showerror("Invalid Address", err)
            return
        current = list(self.lst_allowed_ips.get(0, tk.END))
        if val in current:
            messagebox.showwarning("Duplicate Address", f"Address '{val}' is already in the list.")
            return
        self.lst_allowed_ips.insert(tk.END, val)
        self.var_ip_input.set("")
        self._mark_network_unsaved()

    def _import_allowed_ips_csv(self):
        path = filedialog.askopenfilename(title="Import Allowed IPs from CSV", filetypes=[("CSV files", "*.csv"), ("All files", "*.*")])
        if not path:
            return
        added, errors = 0, []
        current = set(self.lst_allowed_ips.get(0, tk.END))
        try:
            with open(path, "r", encoding="utf-8-sig", newline="") as source:
                for row_no, row in enumerate(csv.reader(source), start=1):
                    if not row or not any(cell.strip() for cell in row):
                        continue
                    value = row[0].strip()
                    if row_no == 1 and value.lower() in {"ip", "ip address", "address", "allowed ip"}:
                        continue
                    if len(row) != 1:
                        errors.append(f"Row {row_no}: expected one column.")
                    elif not self._validate_ip_entry(value)[0]:
                        errors.append(f"Row {row_no}: invalid IP/CIDR '{value}'.")
                    elif value in current:
                        continue
                    else:
                        self.lst_allowed_ips.insert(tk.END, value)
                        current.add(value)
                        added += 1
        except Exception as exc:
            messagebox.showerror("Import Error", f"Could not import CSV:\n{exc}")
            return
        if added:
            self._mark_network_unsaved()
        summary = f"Imported {added} allowed IP/CIDR entr{'y' if added == 1 else 'ies'}."
        if errors:
            summary += "\n\nSkipped invalid rows:\n" + "\n".join(errors[:10])
        messagebox.showinfo("IP CSV Import", summary)

    def _make_student_account(self, student_id, password, requested_set="", existing=None):
        alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"
        if not student_id or any(char not in alphabet for char in student_id):
            raise ValueError("Use letters, numbers, underscores or hyphens for the student ID.")
        accounts = self.roster_accounts if existing is None else existing
        if student_id.casefold() in accounts:
            raise ValueError(f"Student ID {student_id} already exists.")
        if not password.strip():
            raise ValueError("Enter a non-empty password.")
        return {"student_id": student_id, "password_verifier": make_password_verifier(password),
                "requested_set": requested_set}

    def _refresh_account_table(self):
        self.student_roster.delete(*self.student_roster.get_children())
        for key, account in self.roster_accounts.items():
            set_name = account.get("requested_set") or account.get("paper_set_id") or "Automatic"
            self.student_roster.insert("", tk.END, iid=key, values=(account["student_id"], "••••••••", set_name))

    def _add_manual_student_account(self):
        if self._roster_import_running:
            return
        try:
            account = self._make_student_account(self.var_account_id.get().strip(), self.var_account_password.get())
        except ValueError as exc:
            messagebox.showerror("Invalid Account", str(exc))
            return
        self.roster_accounts[account["student_id"].casefold()] = account
        self._refresh_account_table()
        self.var_account_id.set("")
        self.var_account_password.set("")

    def _import_student_accounts_csv(self):
        if self._roster_import_running:
            return
        path = filedialog.askopenfilename(title="Import Student Accounts", filetypes=[("CSV files", "*.csv")])
        if not path:
            return
        pending = dict(self.roster_accounts)
        self._roster_import_running = True
        self.status_var.set("Importing student accounts…")

        def read():
            try:
                result = self._read_roster_csv(path, pending)
            except (OSError, UnicodeError, csv.Error) as exc:
                self.root.after(0, self._finish_roster_import, None, str(exc))
            else:
                self.root.after(0, self._finish_roster_import, result)

        threading.Thread(target=read, daemon=True).start()

    def _read_roster_csv(self, path, pending):
        errors = []
        first_row = True
        with open(path, encoding="utf-8-sig", newline="") as source:
            for row_number, row in enumerate(csv.reader(source, strict=True), 1):
                if not row or not any(value.strip() for value in row):
                    continue
                header = first_row and len(row) >= 2 and row[0].strip().lower() in {"student_id", "student id", "username"} and row[1].strip().lower() == "password"
                first_row = False
                if header:
                    continue
                if len(row) not in (2, 3):
                    errors.append(f"Row {row_number}: expected student ID, password, and optional set.")
                    continue
                requested_set = row[2].strip() if len(row) == 3 else ""
                try:
                    account = self._make_student_account(row[0].strip(), row[1], requested_set, pending)
                except ValueError as exc:
                    errors.append(f"Row {row_number}: {exc}")
                    continue
                pending[account["student_id"].casefold()] = account
        return pending, errors

    def _finish_roster_import(self, result, error=None):
        self._roster_import_running = False
        if error is not None:
            self.status_var.set("Student account import failed.")
            messagebox.showerror("Import Error", f"Could not import the account CSV: {error}")
            return
        pending, errors = result
        added = len(pending) - len(self.roster_accounts)
        self.roster_accounts = pending
        self._refresh_account_table()
        summary = f"Imported {added} accounts."
        self.status_var.set(summary)
        if errors:
            summary += "\n\nSkipped rows:\n" + "\n".join(errors[:10])
        messagebox.showinfo("Account CSV Import", summary)

    def _delete_selected_student_account(self):
        if self._roster_import_running:
            return
        selected = self.student_roster.selection()
        if selected:
            del self.roster_accounts[selected[0]]
            self._refresh_account_table()

    def _delete_all_student_accounts(self):
        if self._roster_import_running:
            return
        if self.roster_accounts and messagebox.askyesno("Delete All Accounts", "Remove all accounts from the draft roster?"):
            self.roster_accounts.clear()
            self._refresh_account_table()

    def _remove_selected_ip(self):
        sel = self.lst_allowed_ips.curselection()
        if not sel:
            messagebox.showinfo("Select Address", "Please select an IP address from the list to remove.")
            return
        self.lst_allowed_ips.delete(sel[0])
        self._mark_network_unsaved()

    def _clear_all_ips(self):
        if not self.lst_allowed_ips.size():
            return
        if messagebox.askyesno("Clear Addresses", "Remove all allowed addresses from the list?"):
            self.lst_allowed_ips.delete(0, tk.END)
            self._mark_network_unsaved()

    def _import_network_config_file(self):
        """
        Loads network settings from a plain text file.
        Lines can be comments (#), mode lines (mode=allow_all / mode=whitelist), or IP/CIDR entries.
        Never executes any imported file as code.
        """
        path = filedialog.askopenfilename(
            title="Import Network Configuration from File",
            filetypes=[("Text & Config Files", "*.txt *.conf *.json"), ("All Files", "*.*")]
        )
        if not path:
            return

        try:
            with open(path, "r", encoding="utf-8") as f:
                content = f.read()
        except Exception as exc:
            messagebox.showerror("Read Error", f"Could not read selected file:\n{exc}")
            return

        imported_mode = None
        imported_ips = []
        errors = []

        # Check if content is JSON
        is_json = False
        try:
            parsed_json = json.loads(content)
            if isinstance(parsed_json, dict):
                is_json = True
                if "allow_all_ips" in parsed_json:
                    imported_mode = "allow_all" if parsed_json["allow_all_ips"] else "whitelist"
                for item in parsed_json.get("allowed_ips", []):
                    item_str = str(item).strip()
                    ok, err = self._validate_ip_entry(item_str)
                    if ok:
                        if item_str not in imported_ips:
                            imported_ips.append(item_str)
                    else:
                        errors.append(f"JSON IP '{item_str}': {err}")
        except Exception:
            is_json = False

        if not is_json:
            for line_no, raw_line in enumerate(content.splitlines(), start=1):
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                lower = line.lower()
                if lower in ("allow_all", "mode=allow_all", "mode:allow_all", "allow_all=true"):
                    imported_mode = "allow_all"
                    continue
                elif lower in ("whitelist", "mode=whitelist", "mode:whitelist", "allow_all=false"):
                    imported_mode = "whitelist"
                    continue
                elif lower.startswith("mode="):
                    val = lower.split("=", 1)[1].strip()
                    imported_mode = "allow_all" if val in ("allow_all", "all") else "whitelist"
                    continue

                ok, err = self._validate_ip_entry(line)
                if ok:
                    if line not in imported_ips:
                        imported_ips.append(line)
                else:
                    errors.append(f"Line {line_no} ('{line}'): {err}")

        if errors:
            warn_msg = f"The file contained {len(errors)} invalid entry/entries:\n" + "\n".join(errors[:5])
            if len(errors) > 5:
                warn_msg += f"\n... and {len(errors) - 5} more."
            warn_msg += "\n\nDo you want to import the valid entries anyway?"
            if not messagebox.askyesno("Validation Warnings", warn_msg):
                return

        summary = (
            f"Import Summary:\n"
            f"- Mode: {'Allow All' if imported_mode == 'allow_all' else ('Allow Specified' if imported_mode == 'whitelist' else 'Unchanged')}\n"
            f"- Valid IP / CIDR entries: {len(imported_ips)}\n\n"
            "Replace existing network configuration settings?"
        )
        if not messagebox.askyesno("Confirm Import", summary):
            return

        if imported_mode:
            self.var_ip_access_mode.set(imported_mode)
        if imported_ips:
            self.lst_allowed_ips.delete(0, tk.END)
            for ip in imported_ips:
                self.lst_allowed_ips.insert(tk.END, ip)

        self._on_ip_mode_changed()
        self._mark_network_unsaved()
        messagebox.showinfo("Import Complete", f"Successfully imported {len(imported_ips)} address(es). Click 'Save Settings' to apply.")

    def _restart_python_teacher_server(self):
        """Gracefully restarts the Python EX server with current network settings."""
        if self.python_server:
            self._stop_python_teacher_server()
        self._launch_python_teacher_server()

    def _tls_identity_path(self):
        return Path(self._base_student_data_dir()) / ".tls" / "teacher-identity.pem"

    def _create_server_certificate(self):
        if self.python_server:
            messagebox.showinfo("Server Running", "Stop the server before replacing its certificate.")
            return
        path = self._tls_identity_path()
        if path.is_file() and not messagebox.askyesno(
            "Replace Certificate", "Create a new certificate? Students will need a copy of the new public certificate."
        ):
            return
        host = simpledialog.askstring(
            "Teacher Server Address",
            "Enter the IPv4 address or DNS name students will use. For testing on this PC, enter 127.0.0.1.",
            parent=self.root,
        )
        if host is None:
            return
        try:
            create_tls_identity(path, host.strip())
        except (ValueError, OSError) as exc:
            messagebox.showerror("Certificate Error", str(exc))
            return
        messagebox.showinfo("Certificate Ready", "Use Export Certificate and give the exported file to students.")

    def _export_server_certificate(self):
        try:
            certificate = public_certificate(self._tls_identity_path())
        except (ValueError, OSError):
            messagebox.showerror("Certificate Missing", "Create the teacher certificate first.")
            return
        destination = filedialog.asksaveasfilename(
            title="Export Public Teacher Certificate", initialfile="secureexam-teacher.pem",
            defaultextension=".pem", filetypes=[("Certificate", "*.pem")]
        )
        if not destination:
            return
        if Path(destination).resolve() == self._tls_identity_path().resolve():
            messagebox.showerror("Certificate Export Failed", "Choose a different file for the public certificate.")
            return
        try:
            Path(destination).write_bytes(certificate)
        except OSError as exc:
            messagebox.showerror("Certificate Export Failed", str(exc))

    def _launch_python_teacher_server(self):
        if self._paper_job_running:
            messagebox.showinfo("Paper Preparation", "Wait until paper preparation finishes.")
            return
        if self.python_server:
            messagebox.showinfo("Server Running", "The Python EX server is already active on TCP port 8085.")
            return
        if not self.current_session_dir:
            messagebox.showwarning(
                "No active exam session",
                "Assign papers to students first. A fresh session folder and submission database will be created for that exam."
            )
            return
        if not (Path(self.current_session_dir) / "students.json").is_file():
            messagebox.showinfo("No Saved Accounts", "Assign paper sets and save the accounts before starting the server.")
            return
        identity = self._tls_identity_path()
        if not identity.is_file():
            messagebox.showinfo("Certificate Required", "Click Create Certificate, then Export Certificate to share the public file with students.")
            return
        try:
            allow_all = (getattr(self, "var_ip_access_mode", tk.StringVar(value="allow_all")).get() == "allow_all")
            allowed_ips = list(self.lst_allowed_ips.get(0, tk.END)) if hasattr(self, "lst_allowed_ips") else []

            self.python_server = network_protocol.SecureExamServer(
                host="0.0.0.0",
                port=8085,
                data_dir=self._student_data_dir(),
                log=self._network_log,
                allowed_ips=allowed_ips,
                allow_all_ips=allow_all,
                tls_context=server_tls_context(identity),
            )
            self.python_server.start()
            self.server_status_var.set("Running · TLS")
            self.lbl_net_server_status.configure(foreground=SUCCESS)
            self._network_log(
                f">>> Started Python EX Exam & Submission Server on TCP port 8085 "
                f"({'all IPs allowed' if allow_all else f'restricted to {len(allowed_ips)} IP/CIDR(s)'})"
            )
            self._refresh_pending_key_releases()
        except Exception as exc:
            self.python_server = None
            self.server_status_var.set("Start failed")
            self.lbl_net_server_status.configure(foreground=ERROR)
            messagebox.showerror("Server Launch Error", str(exc))

    def _stop_python_teacher_server(self):
        if self.python_server:
            self.python_server.stop()
            self.python_server = None
            self.server_status_var.set("Stopped")
            self.lbl_net_server_status.configure(foreground=WARNING)
            self._network_log(">>> Stopped Python EX Exam & Submission Server (TCP 8085).")
            self._refresh_pending_key_releases()
        else:
            messagebox.showinfo("Server Not Running", "Teacher server is not running.")

    def _network_log(self, message):
        def append():
            self.txt_net_log.config(state=tk.NORMAL)
            self.txt_net_log.insert(tk.END, message + "\n")
            self.txt_net_log.see(tk.END)
            self.txt_net_log.config(state=tk.DISABLED)
            if "Successfully recorded submission" in message and hasattr(self, "tree_sub"):
                self._refresh_submissions_view()
                self._history_needs_refresh = True
        self.root.after(0, append)

    def _poll_pending_key_releases(self):
        if not self.root.winfo_exists():
            return
        self._refresh_pending_key_releases()
        self.root.after(1000, self._poll_pending_key_releases)

    def _refresh_pending_key_releases(self):
        if not hasattr(self, "tree_pending_keys"):
            return
        pending = self.python_server.list_pending_key_releases() if self.python_server else []
        pending_by_key = {
            (item["student_id"], item["ip_address"]): item for item in pending
        }
        selected_keys = {self._pending_key_rows[iid] for iid in self.tree_pending_keys.selection()
                         if iid in self._pending_key_rows}

        for iid in self.tree_pending_keys.get_children():
            if iid not in {self._pending_key_iid(k) for k in pending_by_key}:
                self.tree_pending_keys.delete(iid)

        self._pending_key_rows.clear()
        for key, item in pending_by_key.items():
            iid = self._pending_key_iid(key)
            self._pending_key_rows[iid] = key
            values = (
                item["student_id"], item["ip_address"],
                f"{item['exam_id']} — {item['exam_name']}", item["connected_since"]
            )
            if self.tree_pending_keys.exists(iid):
                self.tree_pending_keys.item(iid, values=values)
            else:
                self.tree_pending_keys.insert("", tk.END, iid=iid, values=values)
            if key in selected_keys:
                self.tree_pending_keys.selection_add(iid)
        self._update_release_key_button()

    @staticmethod
    def _pending_key_iid(key):
        return f"{key[0]}@{key[1]}"

    def _on_pending_key_selected(self, event=None):
        self._update_release_key_button()

    def _update_release_key_button(self):
        if not hasattr(self, "btn_release_paper_key"):
            return
        selected = self.tree_pending_keys.selection()
        enabled = bool(selected and selected[0] in self._pending_key_rows and self.python_server)
        self.btn_release_paper_key.configure(state=tk.NORMAL if enabled else tk.DISABLED)

    def _select_all_pending_key_students(self):
        self._refresh_pending_key_releases()
        rows = self.tree_pending_keys.get_children()
        if rows:
            self.tree_pending_keys.selection_set(rows)
        self._update_release_key_button()

    def _deselect_all_pending_key_students(self):
        self.tree_pending_keys.selection_remove(self.tree_pending_keys.selection())
        self._update_release_key_button()

    def _release_selected_paper_key(self):
        selected = self.tree_pending_keys.selection()
        if not selected or not self.python_server:
            return
        eligible = [(iid, self._pending_key_rows.get(iid)) for iid in selected]
        eligible = [(iid, key) for iid, key in eligible if key]
        if not eligible:
            self._refresh_pending_key_releases()
            return
        if not messagebox.askyesno(
            "Distribute Paper Key",
            f"Release each authenticated student's paper key for {len(eligible)} selected waiting session(s)?\n\n"
            "Each key will be released only to its matching live session."
        ):
            return
        outcomes = []
        for iid, key in eligible:
            student_id, ip_address = key
            try:
                released = self.python_server.release_paper_key(student_id, ip_address)
            except Exception:
                released = False
            status = "Released" if released else "Failed — refresh and retry if still waiting"
            self._pending_key_status[key] = status
            outcomes.append(f"{student_id}: {status}")
        self.status_var.set(f"Key release results: {len(outcomes)} student(s) processed.")
        messagebox.showinfo("Key Release Results", "\n".join(outcomes))
        self._refresh_pending_key_releases()

    # =========================================================================
    # TAB 6: STUDENT SUBMISSIONS & TEACHER ANSWER SHEET VIEWER
    # =========================================================================
    def _init_submissions_tab(self):
        ttk.Label(self.tab_submissions, text="Student Submissions & Answer Sheet Review", style='Heading.TLabel').pack(anchor=tk.W)
        ttk.Label(
            self.tab_submissions,
            text="Run the Python EX server for assigned-paper delivery and answer-sheet submission. Review server-recorded "
                 "receipts, filter by examination, and open or export submitted answer sheets. Teacher key release is managed in the Exam Network tab.",
            wraplength=940
        ).pack(anchor=tk.W, pady=(4, 10))

        # Controls & Filter Bar
        ctrl_frame = ttk.LabelFrame(self.tab_submissions, text=" Filter & Controls ", padding=10)
        ctrl_frame.pack(fill=tk.X, pady=(0, 10))

        # Exam selector
        ttk.Label(ctrl_frame, text="Examination:").pack(side=tk.LEFT, padx=(0, 6))
        self.exam_filter_var = tk.StringVar(value="All Examinations")
        self.cb_exam_filter = ttk.Combobox(ctrl_frame, textvariable=self.exam_filter_var, state="readonly", width=28)
        self.cb_exam_filter.pack(side=tk.LEFT, padx=(0, 16))
        self.cb_exam_filter.bind("<<ComboboxSelected>>", lambda e: self._refresh_submissions_view())

        # Search filter
        ttk.Label(ctrl_frame, text="Search Student ID:").pack(side=tk.LEFT, padx=(0, 6))
        self.sub_search_var = tk.StringVar()
        entry_search = ttk.Entry(ctrl_frame, textvariable=self.sub_search_var, width=18)
        entry_search.pack(side=tk.LEFT, padx=(0, 10))
        entry_search.bind("<KeyRelease>", lambda e: self._refresh_submissions_view())

        # Action buttons
        ttk.Button(ctrl_frame, text="Refresh Submissions", style='Action.TButton', command=self._refresh_submissions_view).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(ctrl_frame, text="Open Submissions Folder", command=self._open_submissions_folder).pack(side=tk.LEFT)

        # Statistics summary row
        self.stats_frame = ttk.Frame(self.tab_submissions)
        self.stats_frame.pack(fill=tk.X, pady=(0, 8))
        self.lbl_stats_total = ttk.Label(self.stats_frame, text="Visible Records: 0", font=('Segoe UI', 9, 'bold'))
        self.lbl_stats_total.pack(side=tk.LEFT, padx=12)
        self.lbl_stats_submitted = ttk.Label(self.stats_frame, text="Submitted: 0", foreground=SUCCESS, font=('Segoe UI', 9, 'bold'))
        self.lbl_stats_submitted.pack(side=tk.LEFT, padx=12)
        self.lbl_stats_pending = ttk.Label(self.stats_frame, text="Pending (Not Submitted): 0", foreground=WARNING, font=('Segoe UI', 9, 'bold'))
        self.lbl_stats_pending.pack(side=tk.LEFT, padx=12)

        # Submissions Treeview Table
        table_frame = ttk.LabelFrame(self.tab_submissions, text=" Student Submission Records ", padding=6)
        table_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 10))

        cols = ("student_id", "exam_name", "status", "submitted_at", "filename", "size", "submission_id", "sha256")
        self.tree_sub = ttk.Treeview(table_frame, columns=cols, show="headings", selectmode="browse")

        self.tree_sub.heading("student_id", text="Student ID")
        self.tree_sub.heading("exam_name", text="Examination")
        self.tree_sub.heading("status", text="Status")
        self.tree_sub.heading("submitted_at", text="Submission Timestamp (Local)")
        self.tree_sub.heading("filename", text="Original Filename")
        self.tree_sub.heading("size", text="File Size")
        self.tree_sub.heading("submission_id", text="Submission ID")
        self.tree_sub.heading("sha256", text="SHA-256 Digest")

        self.tree_sub.column("student_id", width=100, anchor=tk.CENTER)
        self.tree_sub.column("exam_name", width=180, anchor=tk.W)
        self.tree_sub.column("status", width=90, anchor=tk.CENTER)
        self.tree_sub.column("submitted_at", width=160, anchor=tk.CENTER)
        self.tree_sub.column("filename", width=150, anchor=tk.W)
        self.tree_sub.column("size", width=80, anchor=tk.E)
        self.tree_sub.column("submission_id", width=110, anchor=tk.CENTER)
        self.tree_sub.column("sha256", width=120, anchor=tk.W)

        sb_y = ttk.Scrollbar(table_frame, orient=tk.VERTICAL, command=self.tree_sub.yview)
        sb_x = ttk.Scrollbar(table_frame, orient=tk.HORIZONTAL, command=self.tree_sub.xview)
        self.tree_sub.configure(yscrollcommand=sb_y.set, xscrollcommand=sb_x.set)

        self.tree_sub.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        sb_y.pack(side=tk.RIGHT, fill=tk.Y, before=self.tree_sub)
        sb_x.pack(side=tk.BOTTOM, fill=tk.X)

        self.tree_sub.bind("<Double-1>", lambda e: self._view_or_download_selected())

        # Bottom Action Bar
        action_bar = ttk.Frame(self.tab_submissions)
        action_bar.pack(fill=tk.X, pady=(4, 0))

        ttk.Button(action_bar, text="Open / Preview Answer Sheet", style='Action.TButton', command=self._view_or_download_selected).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(action_bar, text="Export / Save Copy As...", command=self._export_selected_file).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(action_bar, text="View Submission Receipt", command=self._view_selected_receipt).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(action_bar, text="Allow Resubmission", style='Action.TButton', command=self._allow_selected_resubmission).pack(side=tk.LEFT, padx=(0, 8))
        self.lbl_selected_sub_info = ttk.Label(action_bar, text="Select a submitted student row above to review their answer sheet.", foreground=MUTED_INK)
        self.lbl_selected_sub_info.pack(side=tk.LEFT, padx=10)

        # Initial populate
        self._refresh_submissions_view()

    def _init_earlier_sessions_tab(self):
        ttk.Label(self.tab_earlier_sessions, text="Earlier Sessions", style="Heading.TLabel").pack(anchor=tk.W, pady=(0, 6))
        toolbar = ttk.Frame(self.tab_earlier_sessions)
        toolbar.pack(fill=tk.X, pady=(0, 6))
        self.history_sessions = ttk.Combobox(toolbar, state="readonly", width=42)
        self.history_sessions.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8))
        self.history_sessions.bind("<<ComboboxSelected>>", self._show_history_session)
        for label, action in (
            ("Refresh", self._refresh_session_explorer),
            ("Resume Session", self._resume_selected_session),
            ("Rename Session", self._rename_selected_session),
            ("Delete Session", self._delete_selected_session),
        ):
            ttk.Button(toolbar, text=label, command=action).pack(side=tk.LEFT, padx=(0, 4))

        self.btn_open_explorer_file = ttk.Button(
            toolbar, text="Open File", command=self._open_selected_history_file, state=tk.DISABLED
        )
        self.btn_open_explorer_file.pack(side=tk.LEFT)

        body = ttk.Panedwindow(self.tab_earlier_sessions, orient=tk.HORIZONTAL)
        body.pack(fill=tk.BOTH, expand=True)
        selector = ttk.Frame(body, padding=(0, 0, 6, 0))
        body.add(selector, weight=0)
        preview = ttk.LabelFrame(body, text=" Document Preview ", padding=6)
        body.add(preview, weight=1)
        self.history_pdf = SessionPdfView(preview, DESK)
        self.history_pdf.pack(fill=tk.BOTH, expand=True)

        paper_box = ttk.LabelFrame(selector, text=" Saved Question Papers & Keys ", padding=6)
        paper_box.pack(fill=tk.X, pady=(0, 8))
        self.history_papers = ttk.Combobox(paper_box, state="readonly", width=34)
        self.history_papers.pack(fill=tk.X)
        self.history_papers.bind("<<ComboboxSelected>>", self._open_history_paper)

        submissions_box = ttk.LabelFrame(selector, text=" Student Submissions ", padding=6)
        submissions_box.pack(fill=tk.BOTH, expand=True)
        canvas = tk.Canvas(submissions_box, width=425, background=PANEL, highlightthickness=0, yscrollincrement=24)
        scrollbar = ttk.Scrollbar(submissions_box, orient=tk.VERTICAL, command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.history_students = ttk.Frame(canvas)
        window = canvas.create_window(0, 0, anchor=tk.NW, window=self.history_students)
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(window, width=event.width))
        self.history_students.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
        self.history_student_canvas = canvas
        self._history_needs_refresh = False
        self._refresh_session_explorer()
        self.notebook.bind("<<NotebookTabChanged>>", self._refresh_history_when_visible, add=True)

    def _refresh_history_when_visible(self, _event=None):
        if self._history_needs_refresh and self.notebook.select() == str(self._tab_shells['earlier_sessions']):
            self._refresh_session_explorer()

    def _session_records(self):
        sessions_dir = self._session_storage_dir()
        if not os.path.isdir(sessions_dir):
            return []
        records = []
        for folder in os.listdir(sessions_dir):
            path = os.path.join(sessions_dir, folder)
            manifest_path = os.path.join(path, "session.json")
            if not os.path.isdir(path) or not os.path.isfile(manifest_path) or folder.startswith(".deleting-"):
                continue
            try:
                with open(manifest_path, "r", encoding="utf-8") as source:
                    manifest = json.load(source)
                if not isinstance(manifest, dict):
                    continue
                if not manifest.get("session_id"):
                    manifest["session_id"] = folder
                if not manifest.get("session_name"):
                    manifest["session_name"] = folder
                records.append({"path": path, "manifest": manifest})
            except (OSError, ValueError, TypeError):
                continue
        return sorted(records, key=lambda record: str(record["manifest"].get("created_at") or ""), reverse=True)

    def _current_session_name(self):
        for record in self._session_records():
            if record["manifest"].get("session_id") == self.current_session_id:
                return record["manifest"].get("session_name", "Session")
        return "Session"

    def _selected_session_record(self):
        return self._selected_explorer_record

    def _resume_selected_session(self):
        if self._roster_import_running:
            messagebox.showinfo("Roster Import", "Wait for the CSV import to finish.")
            return
        if self._paper_job_running or self.python_server:
            messagebox.showinfo("Exam in Progress", "Stop the server and wait for paper preparation before switching sessions.")
            return
        record = self._selected_session_record()
        if not record:
            return
        manifest = record["manifest"]
        session = Path(record["path"])
        try:
            accounts = json.loads((session / "students.json").read_text(encoding="utf-8"))
            if not isinstance(accounts, list) or not accounts:
                raise ValueError("This session has no saved student accounts.")
            roster = {}
            for account in accounts:
                student_id = account["student_id"]
                if not isinstance(student_id, str) or not student_id:
                    raise ValueError("This session has an invalid student ID.")
                if not account.get("password_verifier") and not account.get("password_sha256"):
                    raise ValueError("One of the saved accounts has no password verifier.")
                roster[student_id.casefold()] = dict(account)
            exam_id = manifest.get("exam_id")
            db_path = session / "secureexam.db"
            if not exam_id or not db_path.is_file():
                raise ValueError("This session is missing its exam ID or database.")
            paper_path = session / "question-paper.json"
            paper = json.loads(paper_path.read_text(encoding="utf-8")) if paper_path.is_file() else None
            if paper is not None and (not isinstance(paper, dict) or not isinstance(paper.get("questions"), list)):
                raise ValueError("This session's question paper is invalid.")
            db = SubmissionDB(str(db_path))
        except (OSError, ValueError, TypeError, KeyError, sqlite3.Error) as exc:
            messagebox.showerror("Could Not Resume Session", str(exc))
            return
        self.current_session_dir = str(session)
        self.current_session_id = manifest["session_id"]
        self.current_exam_id = exam_id
        self.db = db
        self.active_paper_data = paper
        self.roster_accounts = roster
        self._refresh_account_table()
        self.selected_q_index = -1
        self.last_pdf_path = None
        self.btn_open_pdf.configure(state=tk.DISABLED)
        self.btn_open_dir.configure(state=tk.DISABLED)
        self.btn_export.configure(state=tk.NORMAL if paper else tk.DISABLED)
        if paper:
            self._populate_review_ui()
        else:
            self.q_tree.delete(*self.q_tree.get_children())
            self.lbl_paper_summary.configure(text="No editable paper saved for this session.")
        self.session_folder_var.set(f"Active session · {manifest['session_name']}")
        self.exam_filter_var.set("All Examinations")
        self._refresh_submissions_view()
        self.status_var.set(f"Resumed {manifest['session_name']}. Start the server when ready.")
        self.notebook.select(self._tab_shells['network'])

    def _refresh_session_explorer(self, select_session_id=None):
        if not hasattr(self, "history_sessions"):
            return
        if self._close_student_notes is not None and not self._close_student_notes():
            return
        self._history_needs_refresh = False
        old = self._selected_explorer_record
        target = select_session_id or (old["manifest"].get("session_id") if old else None)
        self.history_records = self._session_records()
        labels = []
        for record in self.history_records:
            manifest = record["manifest"]
            assessment = manifest.get("assessment_type", "")
            if not assessment:
                try:
                    with open(os.path.join(record["path"], "question-paper.json"), encoding="utf-8") as source:
                        assessment = json.load(source).get("exam_config", {}).get("assessment_type", "")
                except (OSError, ValueError, AttributeError):
                    pass
            date = manifest.get("exam_date") or str(manifest.get("created_at") or "")[:10]
            labels.append(" · ".join(value for value in (manifest["session_name"], assessment, date) if value))
        self.history_sessions.configure(values=labels)
        if labels:
            index = next((i for i, record in enumerate(self.history_records)
                          if record["manifest"].get("session_id") == target), 0)
            self.history_sessions.current(index)
        else:
            self.history_sessions.set("No saved sessions")
        self._show_history_session()

    def _show_history_session(self, _event=None):
        index = self.history_sessions.current()
        if self._close_student_notes is not None and not self._close_student_notes():
            self.history_sessions.current(self.history_records.index(self._selected_explorer_record))
            return
        self._selected_explorer_record = self.history_records[index] if index >= 0 else None
        self._show_history_pdf(None)
        self.history_paper_paths = []
        for widget in self.history_students.winfo_children():
            widget.destroy()
        self.history_student_canvas.yview_moveto(0)
        record = self._selected_explorer_record
        if record is None:
            self.history_papers.configure(values=())
            self.history_papers.set("No saved papers")
            return

        session = Path(record["path"])
        self.history_paper_paths = sorted(
            path for folder in ("sets", "exports")
            for path in (session / folder).rglob("*")
            if path.is_file() and path.suffix.lower() == ".pdf"
        )
        self.history_papers.configure(values=[path.relative_to(session).as_posix() for path in self.history_paper_paths])
        self.history_papers.set("Choose a saved PDF" if self.history_paper_paths else "No saved papers")

        try:
            db_path = session / "secureexam.db"
            submissions = SubmissionDB(str(db_path), read_only=True).list_all_submissions() if db_path.is_file() else []
        except sqlite3.Error as exc:
            ttk.Label(self.history_students, text=f"Could not read the submission records.\n{exc}", wraplength=290).pack(anchor=tk.W)
            return
        if not submissions:
            ttk.Label(self.history_students, text="No submissions recorded.").pack(anchor=tk.W)
            return

        submissions.sort(key=lambda item: (item["student_id"], item.get("submission_timestamp_utc", "")))
        note_previews = {}
        for submission in submissions:
            student_id = submission["student_id"]
            filename = submission.get("original_filename", "Answer sheet")
            path = self._history_submission_path(session, submission)
            note_path = student_submission_folder(session / "submissions", student_id) / "notes.txt"
            if note_path not in note_previews:
                preview = tk.StringVar(master=self.history_students)
                try:
                    with note_path.open(encoding="utf-8") as source:
                        preview.set(self._note_excerpt(source.read(512)))
                except FileNotFoundError:
                    preview.set("No notes yet.")
                except (OSError, UnicodeError):
                    preview.set("Notes unavailable.")
                note_previews[note_path] = preview
            self._add_history_submission_row(session, student_id, filename, path, note_path, note_previews[note_path])

    def _add_history_submission_row(self, session, student_id, filename, path, note_path, preview):
        row = tk.PanedWindow(self.history_students, orient=tk.HORIZONTAL, background=RULE,
                             bd=1, sashwidth=7, sashrelief=tk.GROOVE, opaqueresize=True)
        row.pack(fill=tk.X, pady=(0, 6))
        file_panel = ttk.Frame(row, padding=6)
        notes_panel = ttk.Frame(row, padding=6)
        row.add(file_panel, width=243, minsize=216, stretch="never")
        row.add(notes_panel, minsize=140, stretch="always")

        show_name = filename if len(filename) <= 50 else f"{filename[:33]}…{filename[-16:]}"
        file_card = tk.Frame(file_panel, background=PANEL, highlightbackground=PANEL,
                             highlightcolor=GREEN, highlightthickness=1, takefocus=True)
        file_card.pack(anchor=tk.NW)
        id_label = ttk.Label(file_card, text=student_id, style="SubHeading.TLabel", wraplength=190)
        id_label.pack(anchor=tk.W)
        filename_label = ttk.Label(file_card, text=show_name, foreground=MUTED_INK,
                                   wraplength=190, justify=tk.LEFT)
        filename_label.pack(anchor=tk.W, pady=(2, 0))

        def open_submission(_event):
            file_card.focus_set()
            if path.suffix.lower() == ".pdf":
                self._show_history_pdf(path)
            else:
                self._open_explorer_file(path)
            return "break"

        for target in (file_panel, file_card, id_label, filename_label):
            target.configure(cursor="hand2")
            target.bind("<Button-1>", open_submission)
        file_card.bind("<Return>", open_submission)
        file_card.bind("<space>", open_submission)

        notes_card = tk.Frame(notes_panel, background=PANEL, highlightbackground=PANEL,
                              highlightcolor=GREEN, highlightthickness=1, takefocus=True)
        notes_card.pack(fill=tk.X)
        notes_label = ttk.Label(notes_card, text="Notes", style="SubHeading.TLabel")
        notes_label.pack(anchor=tk.W)
        excerpt = ttk.Label(notes_card, textvariable=preview, width=1, foreground=MUTED_INK)
        excerpt.pack(fill=tk.X, pady=(2, 0))
        # Allow both lines of a wrapped filename before the sash is moved.
        file_height = id_label.winfo_reqheight() + filename_label.winfo_reqheight() + 4
        notes_height = notes_label.winfo_reqheight() + excerpt.winfo_reqheight() + 4
        row.configure(height=max(file_height, notes_height) + 14)

        def toggle_notes(_event):
            notes_card.focus_set()
            self._edit_student_notes(session, note_path, notes_card, excerpt, preview)
            return "break"

        for target in (notes_panel, notes_card, notes_label, excerpt):
            target.configure(cursor="hand2")
            target.bind("<Button-1>", toggle_notes)
        notes_card.bind("<Return>", toggle_notes)
        notes_card.bind("<space>", toggle_notes)

    @staticmethod
    def _note_excerpt(text):
        excerpt = " ".join(text.split())
        return (excerpt[:139] + "…" if len(excerpt) > 140 else excerpt) or "No notes yet."

    @staticmethod
    def _history_submission_path(session, submission):
        base = session / "submissions"
        filename = Path(submission.get("stored_filename") or submission["storage_path"]).name
        student_folder = student_submission_folder(base, submission["student_id"])
        saved = Path(submission["storage_path"])
        for candidate in (student_folder / filename, base / filename, saved):
            if candidate.is_file() and candidate.resolve().is_relative_to(base.resolve()):
                return candidate
        return student_folder / filename

    def _open_history_paper(self, _event=None):
        index = self.history_papers.current()
        if index >= 0:
            self._show_history_pdf(self.history_paper_paths[index])

    def _show_history_pdf(self, path):
        self._selected_explorer_file = path if path and path.is_file() else None
        self.btn_open_explorer_file.configure(state=tk.NORMAL if self._selected_explorer_file else tk.DISABLED)
        if path is None:
            self.history_pdf.clear("Select a saved paper or a student submission.")
        elif self._selected_explorer_file is None:
            self.history_pdf.clear("This PDF is missing from the session.")
        else:
            self.history_pdf.open_pdf(path)

    def _open_selected_history_file(self):
        if self._selected_explorer_file is not None:
            self._open_explorer_file(self._selected_explorer_file)

    def _edit_student_notes(self, session, path, notes_card, excerpt, preview):
        if self._close_student_notes is not None:
            already_open = not excerpt.winfo_manager()
            if not self._close_student_notes() or already_open:
                return
        try:
            initial = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            initial = ""
        except (OSError, UnicodeError) as exc:
            messagebox.showerror("Notes Unavailable", str(exc), parent=self.root)
            return

        notes_panel = notes_card.master
        row = notes_panel.master
        collapsed_height = row.winfo_reqheight()
        excerpt.pack_forget()
        panel = ttk.Frame(notes_panel, cursor="arrow")
        panel.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
        editor_frame = ttk.Frame(panel)
        editor_frame.pack(fill=tk.BOTH, expand=True)
        editor = tk.Text(editor_frame, width=1, height=5, wrap=tk.WORD, undo=True)
        editor.insert("1.0", initial)
        editor.edit_reset()
        scrollbar = ttk.Scrollbar(editor_frame, orient=tk.VERTICAL, command=editor.yview)
        editor.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        editor.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        def collapse():
            self._close_student_notes = None
            panel.destroy()
            excerpt.pack(fill=tk.X, pady=(2, 0))
            row.configure(height=collapsed_height)
            notes_card.focus_set()

        def save():
            if not session.is_dir():
                messagebox.showerror("Notes Save Failed", "The session folder is missing.", parent=self.root)
                return False
            contents = editor.get("1.0", "end-1c")
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                temp = path.with_name(".notes.tmp")
                temp.write_text(contents, encoding="utf-8")
                temp.replace(path)
            except OSError as exc:
                messagebox.showerror("Notes Save Failed", str(exc), parent=self.root)
                return False
            preview.set(self._note_excerpt(contents))
            collapse()
            return True

        def close():
            if editor.get("1.0", "end-1c") != initial:
                decision = messagebox.askyesnocancel("Unsaved Notes", "Save changes to these notes?", parent=self.root)
                if decision is None:
                    return False
                if decision:
                    return save()
            collapse()
            return True

        ttk.Button(panel, text="Save Notes", style="Action.TButton", command=save).pack(anchor=tk.E, pady=(6, 0))
        self._close_student_notes = close
        # PanedWindow does not recalculate its height when a pane gains content.
        row.update_idletasks()
        row.configure(height=notes_panel.winfo_reqheight() + 2 * int(row.cget("bd")))
        editor.focus_set()

    def _rename_selected_session(self):
        record = self._selected_session_record()
        if not record:
            messagebox.showwarning("Select Session", "Select a session first.")
            return
        manifest = record["manifest"]
        name = simpledialog.askstring("Rename Session", "Enter a session name (1–100 characters):", initialvalue=manifest.get("session_name", "Session"), parent=self.root)
        if name is None:
            return
        name = name.strip()
        if not name or len(name) > 100:
            messagebox.showerror("Invalid Session Name", "Session name must contain 1 to 100 characters.")
            return
        old_name = manifest.get("session_name", "Session")
        manifest["session_name"] = name
        manifest_path = os.path.join(record["path"], "session.json")
        try:
            temp_path = manifest_path + ".tmp"
            with open(temp_path, "w", encoding="utf-8") as output:
                json.dump(manifest, output, indent=2, ensure_ascii=False)
            os.replace(temp_path, manifest_path)
            self._refresh_session_explorer(select_session_id=manifest.get("session_id"))
        except Exception as exc:
            manifest["session_name"] = old_name
            messagebox.showerror("Rename Failed", f"Could not save the session name: {exc}")

    def _delete_selected_session(self):
        if self._paper_job_running:
            return
        record = self._selected_session_record()
        if not record:
            messagebox.showwarning("Select Session", "Select a session to delete.")
            return
        name = record["manifest"].get("session_name", "Session")
        if not messagebox.askyesno("Delete Session Permanently", f"Delete '{name}' and all associated files, submissions, notes, and database? This action cannot be undone.", icon="warning"):
            return
        if self.python_server and record["path"] == self.current_session_dir:
            messagebox.showerror("Stop Server First", "Stop the exam server before deleting its active session.")
            return
        if self._close_student_notes is not None and not self._close_student_notes():
            return
        self._show_history_pdf(None)
        try:
            delete_managed_session(os.path.abspath(self._session_storage_dir()), record["path"], record["manifest"].get("session_id", os.path.basename(record["path"])))
        except (OSError, ValueError) as exc:
            messagebox.showerror("Deletion Incomplete", f"The session could not be deleted:\n{exc}")
            return
        if self.current_session_id == record["manifest"].get("session_id"):
            self.current_session_dir = None
            self.current_session_id = None
            self.current_exam_id = None
            self.db = SubmissionDB(os.path.join(self._preview_data_dir, "secureexam.db"))
            self.session_folder_var.set("No active exam session")
            self.exam_filter_var.set("All Examinations")
            self._refresh_submissions_view()
        self._selected_explorer_record = None
        self._refresh_session_explorer()

    def _open_explorer_file(self, path):
        if not path.is_file():
            messagebox.showerror("File Not Found", f"{path.name} is missing from the session.", parent=self.root)
            return
        try:
            os.startfile(path)
        except OSError as exc:
            messagebox.showerror("Could Not Open File", str(exc))

    def _open_submissions_folder(self):
        sdir = os.path.join(self._student_data_dir(), "submissions")
        os.makedirs(sdir, exist_ok=True)
        try:
            os.startfile(sdir)
        except Exception as e:
            messagebox.showerror("Error", f"Could not open folder: {e}")

    def _refresh_submissions_view(self):
        """Populates the treeview with actual submissions merged with student roster."""
        # 1. Update exams dropdown
        exams = self.db.list_all_exams()
        selected_session_name = ""
        if self.current_session_dir:
            try:
                with open(os.path.join(self.current_session_dir, "session.json"), "r", encoding="utf-8") as source:
                    selected_session_name = json.load(source).get("session_name", "")
            except (OSError, ValueError, TypeError):
                pass
        exam_opts = ["All Examinations"] + [
            f"{e['exam_id']} — {selected_session_name} / {e['exam_name']}" if selected_session_name else f"{e['exam_id']} — {e['exam_name']}"
            for e in exams
        ]
        curr = self.exam_filter_var.get()
        self.cb_exam_filter["values"] = exam_opts
        if curr not in exam_opts:
            self.exam_filter_var.set("All Examinations")

        # 2. Get registered students
        data_dir = self._student_data_dir()
        students_file = os.path.join(data_dir, "students.json")
        roster_ids = []
        if os.path.exists(students_file):
            try:
                with open(students_file, "r", encoding="utf-8") as f:
                    roster_ids = [s["student_id"] for s in json.load(f)]
            except Exception:
                pass

        # 3. Get all submissions from DB
        submissions = self.db.list_all_submissions()

        # Clear existing rows
        for item in self.tree_sub.get_children():
            self.tree_sub.delete(item)

        filter_exam_selection = self.exam_filter_var.get()
        filter_exam_id = filter_exam_selection.split(" — ")[0] if " — " in filter_exam_selection else None
        search_query = self.sub_search_var.get().strip().lower()

        total_count = 0
        submitted_count = 0
        pending_count = 0

        # Keep separate records for a student who submits to multiple exams.
        self._visible_submissions.clear()
        assigned_pairs = set()
        papers_dir = os.path.join(data_dir, "papers")
        if os.path.isdir(papers_dir):
            for paper_file in os.listdir(papers_dir):
                if not paper_file.lower().endswith(".json"):
                    continue
                try:
                    with open(os.path.join(papers_dir, paper_file), "r", encoding="utf-8") as f:
                        paper_data = json.load(f)
                    cfg = paper_data.get("exam_config", {})
                    assigned_exam_id = paper_data.get("exam_id") or f"{cfg.get('course_code', 'BCSE308L')}_{cfg.get('session', 'MAIN')}".replace(" ", "_")
                    assigned_pairs.add((os.path.splitext(paper_file)[0], assigned_exam_id))
                except (OSError, ValueError, TypeError):
                    continue
        if not assigned_pairs and roster_ids and self.active_paper_data:
            cfg = self.active_paper_data.get("exam_config", {})
            active_exam_id = f"{cfg.get('course_code', 'BCSE308L')}_{cfg.get('session', 'MAIN')}".replace(" ", "_")
            assigned_pairs.update((s_id, active_exam_id) for s_id in roster_ids)

        submitted_pairs = {(s.get("student_id"), s.get("exam_id")) for s in submissions}
        if filter_exam_id:
            selected_subs = [s for s in submissions if s.get("exam_id") == filter_exam_id]
            entries = [(s["student_id"], s, s.get("exam_id")) for s in selected_subs]
            entries.extend((s_id, None, exam_id) for s_id, exam_id in assigned_pairs
                           if exam_id == filter_exam_id and (s_id, exam_id) not in submitted_pairs)
        else:
            entries = [(s["student_id"], s, s.get("exam_id")) for s in submissions]
            entries.extend((s_id, None, exam_id) for s_id, exam_id in assigned_pairs
                           if (s_id, exam_id) not in submitted_pairs)

        for row_no, (s_id, sub, row_exam_id) in enumerate(entries):
            if search_query and search_query not in s_id.lower():
                continue
            total_count += 1
            row_id = f"submission_{row_no}"
            self._visible_submissions[row_id] = sub
            if sub:
                submitted_count += 1
                utc_time = sub.get("submission_timestamp_utc", "")
                try:
                    dt = datetime.datetime.fromisoformat(utc_time.replace("Z", "+00:00")).astimezone()
                    local_time = dt.strftime("%Y-%m-%d %H:%M:%S %Z")
                except Exception:
                    local_time = utc_time
                size = sub.get("file_size", 0)
                size_str = f"{size / 1024:.1f} KB" if size < 1024 * 1024 else f"{size / (1024*1024):.2f} MB"
                exam_display = sub.get("exam_name") or sub.get("exam_id", "N/A")
                sha256 = sub.get("file_hash_sha256", "")
                self.tree_sub.insert("", tk.END, iid=row_id, values=(
                    s_id, exam_display, "Submitted", local_time,
                    sub.get("original_filename", "N/A"), size_str,
                    sub.get("submission_id", "N/A"), sha256[:16] + ("…" if sha256 else "")
                ), tags=("submitted",))
            else:
                pending_count += 1
                exam_label = next((e.get("exam_name") for e in exams if e.get("exam_id") == row_exam_id), row_exam_id or "—")
                self.tree_sub.insert("", tk.END, iid=row_id, values=(
                    s_id, exam_label, "Not Submitted", "—", "—", "—", "—", "—"
                ), tags=("pending",))

        self.tree_sub.tag_configure("submitted", foreground=SUCCESS)
        self.tree_sub.tag_configure("pending", foreground=WARNING)

        self.lbl_stats_total.config(text=f"Visible Records: {total_count}")
        self.lbl_stats_submitted.config(text=f"Submitted: {submitted_count}")
        self.lbl_stats_pending.config(text=f"Pending: {pending_count}")
        if submitted_count == 0:
            empty_message = "No student submissions have been received for this session yet."
            self.lbl_selected_sub_info.config(text=empty_message)

    def _get_selected_submission(self) -> Optional[dict]:
        sel = self.tree_sub.selection()
        if not sel:
            messagebox.showinfo("Selection Required", "Please select a student from the submissions table.")
            return None
        sub = self._visible_submissions.get(sel[0])
        if sub:
            return sub
        student_id = self.tree_sub.item(sel[0], "values")[0]
        messagebox.showinfo("No Submission", f"Student '{student_id}' has not submitted an answer sheet for the selected examination.")
        return None

    def _view_or_download_selected(self):
        sub = self._get_selected_submission()
        if not sub:
            return

        storage_path = sub.get("storage_path", "")
        if not storage_path or not os.path.exists(storage_path):
            messagebox.showerror("File Not Found", f"The submitted file was not found on the server at:\n{storage_path}")
            return

        try:
            os.startfile(storage_path)
            self.lbl_selected_sub_info.config(text=f"Opened: {os.path.basename(storage_path)} for {sub['student_id']}")
        except Exception as exc:
            messagebox.showerror("Error Opening File", f"Could not launch viewer for {storage_path}:\n{exc}")

    def _view_selected_receipt(self):
        sub = self._get_selected_submission()
        if not sub:
            return
        submitted_utc = sub.get("submission_timestamp_utc", "N/A")
        try:
            submitted_local = datetime.datetime.fromisoformat(submitted_utc.replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")
        except Exception:
            submitted_local = submitted_utc
        receipt = (
            "SECUREEXAM-LAN — OFFICIAL ANSWER-SHEET SUBMISSION RECEIPT\n"
            "========================================================\n"
            f"STATUS:              {sub.get('submission_status', 'SUBMITTED')}\n"
            f"SUBMISSION ID:       {sub.get('submission_id', 'N/A')}\n"
            f"STUDENT ID:          {sub.get('student_id', 'N/A')}\n"
            f"EXAMINATION:         {sub.get('exam_name') or sub.get('exam_id', 'N/A')} ({sub.get('exam_id', 'N/A')})\n"
            f"SUBMISSION TIME:     {submitted_local}\n"
            f"SUBMISSION TIME UTC: {submitted_utc}\n"
            f"FILE:                {sub.get('original_filename', 'N/A')} ({sub.get('file_size', 0)} bytes)\n"
            f"SHA-256:             {sub.get('file_hash_sha256', 'N/A')}\n"
        )
        messagebox.showinfo("Submission Receipt", receipt)
        if not messagebox.askyesno("Save a Copy", "Would you like to save this receipt as a text file?"):
            return
        destination = filedialog.asksaveasfilename(
            title="Save Submission Receipt",
            initialfile=f"Receipt_{sub.get('student_id', 'student')}_{sub.get('exam_id', 'exam')}.txt",
            defaultextension=".txt",
            filetypes=[("Text receipt", "*.txt"), ("All files", "*.*")]
        )
        if not destination:
            return
        try:
            with open(destination, "w", encoding="utf-8", newline="\n") as receipt_file:
                receipt_file.write(receipt)
            messagebox.showinfo("Receipt Saved", f"Submission receipt saved to:\n{destination}")
        except OSError as exc:
            messagebox.showerror("Could Not Save Receipt", str(exc))

    def _allow_selected_resubmission(self):
        sub = self._get_selected_submission()
        if not sub:
            return
        student_id = sub.get("student_id", "")
        exam_id = sub.get("exam_id", "")
        approved = messagebox.askyesno(
            "Allow Resubmission",
            f"Allow {student_id} to submit another answer sheet for {sub.get('exam_name') or exam_id}?\n\n"
            "The current receipt will be cleared from the active submission list. The uploaded file will remain in the session folder as an audit copy. Ask the student to refresh their receipt/status or reconnect before submitting again."
        )
        if not approved:
            return
        try:
            if self.python_server:
                with self.python_server._submission_lock:
                    previous = self.db.allow_resubmission(student_id, exam_id)
            else:
                previous = self.db.allow_resubmission(student_id, exam_id)
            if not previous:
                messagebox.showinfo("No Active Submission", "This student no longer has a recorded submission for the selected exam.")
                self._refresh_submissions_view()
                return
            self._network_log(f"Teacher enabled resubmission for {student_id} in {exam_id}; previous file retained on disk")
            self._refresh_submissions_view()
            self._history_needs_refresh = True
            messagebox.showinfo(
                "Resubmission Enabled",
                f"{student_id} can now submit again for {exam_id}. Ask them to click Refresh Status / Receipt in the student app, or reconnect."
            )
        except Exception as exc:
            messagebox.showerror("Could Not Enable Resubmission", str(exc))

    def _export_selected_file(self):
        sub = self._get_selected_submission()
        if not sub:
            return

        storage_path = sub.get("storage_path", "")
        if not storage_path or not os.path.exists(storage_path):
            messagebox.showerror("File Not Found", f"Submitted file does not exist on disk:\n{storage_path}")
            return

        orig_name = sub.get("original_filename", "answersheet.pdf")
        dest = filedialog.asksaveasfilename(
            title=f"Save Copy of {sub['student_id']}'s Answer Sheet",
            initialfile=f"{sub['student_id']}_{orig_name}",
            defaultextension=os.path.splitext(orig_name)[1]
        )
        if not dest:
            return

        try:
            import shutil
            shutil.copyfile(storage_path, dest)
            messagebox.showinfo("Export Successful", f"Saved answer sheet to:\n{dest}")
        except Exception as exc:
            messagebox.showerror("Export Failed", str(exc))

    def _on_window_close(self):
        if self._close_student_notes is not None and not self._close_student_notes():
            return
        if self.python_server:
            self.python_server.stop()
        self.history_pdf.clear("")
        if getattr(self, "_preview_data_dir", None):
            import shutil
            shutil.rmtree(self._preview_data_dir, ignore_errors=True)
        self.root.destroy()


def launch_gui():
    """Starts the GUI application."""
    root = tk.Tk()
    app = SecureExamGUI(root)
    root.mainloop()


if __name__ == "__main__":
    launch_gui()
