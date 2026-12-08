"""
SecureExam-LAN Database & Submission Management Layer
Uses SQLite for persistent, ACID-compliant storage of:
- Exams
- Students
- Submissions (enforcing UNIQUE(student_id, exam_id))
- Security / Audit logs
"""
import os
import sqlite3
import datetime
import hashlib
from contextlib import contextmanager
from pathlib import Path
from typing import Optional, Dict, Any, List, Tuple

DEFAULT_DB_PATH = os.path.join(
    os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "teacher-data")),
    "secureexam.db"
)


class SubmissionDB:
    def __init__(self, db_path: str = DEFAULT_DB_PATH, *, read_only=False):
        self.db_path = os.path.abspath(db_path)
        self.read_only = read_only
        if not read_only:
            os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
            self._init_db()

    @contextmanager
    def _get_connection(self):
        if self.read_only:
            conn = sqlite3.connect(Path(self.db_path).as_uri() + "?mode=ro", uri=True, timeout=10.0)
        else:
            conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
        finally:
            conn.close()

    def _init_db(self):
        """Initializes tables and indices with backward compatible schema."""
        with self._get_connection() as conn:
            cursor = conn.cursor()
            
            # Exams table
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS exams (
                exam_id TEXT PRIMARY KEY,
                exam_name TEXT NOT NULL,
                course_code TEXT,
                exam_date TEXT,
                session_id TEXT REFERENCES sessions(session_id) ON DELETE CASCADE,
                created_at TEXT NOT NULL
            );
            """)

            cursor.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                session_name TEXT NOT NULL,
                created_at TEXT NOT NULL,
                teacher_id TEXT
            );
            """)
            exam_columns = {row[1] for row in cursor.execute("PRAGMA table_info(exams)").fetchall()}
            if "session_id" not in exam_columns:
                cursor.execute("ALTER TABLE exams ADD COLUMN session_id TEXT;")

            # Students table (matching design specification)
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS students (
                student_id TEXT PRIMARY KEY,
                mac_address TEXT,
                registered_ip TEXT,
                status TEXT DEFAULT 'ACTIVE',
                created_at TEXT NOT NULL
            );
            """)

            # Submissions table with strict UNIQUE(student_id, exam_id) constraint
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS submissions (
                submission_id TEXT PRIMARY KEY,
                student_id TEXT NOT NULL,
                exam_id TEXT NOT NULL,
                session_id TEXT REFERENCES sessions(session_id) ON DELETE CASCADE,
                original_filename TEXT NOT NULL,
                stored_filename TEXT NOT NULL,
                storage_path TEXT NOT NULL,
                file_size INTEGER NOT NULL,
                file_hash_sha256 TEXT NOT NULL,
                submission_timestamp_utc TEXT NOT NULL,
                submission_status TEXT NOT NULL,
                UNIQUE(student_id, exam_id)
            );
            """)
            submission_columns = {row[1] for row in cursor.execute("PRAGMA table_info(submissions)").fetchall()}
            if "session_id" not in submission_columns:
                cursor.execute("ALTER TABLE submissions ADD COLUMN session_id TEXT;")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_exams_session_id ON exams(session_id);")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_submissions_session_id ON submissions(session_id);")

            # Security / Audit log table
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS audit_logs (
                log_id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp_utc TEXT NOT NULL,
                event_type TEXT NOT NULL,
                student_id TEXT,
                ip_address TEXT,
                details TEXT
            );
            """)
            
            conn.commit()

    def register_session(self, session_id: str, session_name: str, created_at: str, teacher_id: str = ""):
        with self._get_connection() as conn:
            conn.execute("""INSERT INTO sessions (session_id, session_name, created_at, teacher_id)
                VALUES (?, ?, ?, ?) ON CONFLICT(session_id) DO UPDATE SET
                session_name=excluded.session_name, teacher_id=excluded.teacher_id;""",
                (session_id, session_name, created_at, teacher_id or None))
            conn.commit()

    def rename_session(self, session_id: str, session_name: str) -> bool:
        with self._get_connection() as conn:
            cursor = conn.execute("UPDATE sessions SET session_name=? WHERE session_id=?", (session_name, session_id))
            conn.commit()
            return cursor.rowcount == 1

    def register_exam(self, exam_id: str, exam_name: str, course_code: str = "", exam_date: str = "", session_id: str = ""):
        utc_now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        with self._get_connection() as conn:
            conn.execute("""
            INSERT INTO exams (exam_id, exam_name, course_code, exam_date, session_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(exam_id) DO UPDATE SET
                exam_name=excluded.exam_name,
                course_code=excluded.course_code,
                exam_date=excluded.exam_date,
                session_id=COALESCE(excluded.session_id, exams.session_id);
            """, (exam_id, exam_name, course_code, exam_date, session_id or None, utc_now))
            conn.commit()

    def register_student(self, student_id: str, registered_ip: str = ""):
        utc_now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        with self._get_connection() as conn:
            conn.execute("""
            INSERT INTO students (student_id, registered_ip, created_at)
            VALUES (?, ?, ?)
            ON CONFLICT(student_id) DO UPDATE SET registered_ip=excluded.registered_ip;
            """, (student_id, registered_ip, utc_now))
            conn.commit()

    def get_submission(self, student_id: str, exam_id: str) -> Optional[Dict[str, Any]]:
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            SELECT s.*, e.exam_name 
            FROM submissions s
            LEFT JOIN exams e ON s.exam_id = e.exam_id
            WHERE s.student_id = ? AND s.exam_id = ?;
            """, (student_id, exam_id))
            row = cursor.fetchone()
            if row:
                return dict(row)
            return None

    def allow_resubmission(self, student_id: str, exam_id: str) -> Optional[Dict[str, Any]]:
        """Remove the active receipt so the student can submit again.

        The uploaded file is intentionally retained on disk as an audit copy;
        this only clears the one-submission database lock for this exam.
        """
        with self._get_connection() as conn:
            conn.execute("BEGIN IMMEDIATE;")
            cursor = conn.execute(
                "SELECT * FROM submissions WHERE student_id = ? AND exam_id = ?;",
                (student_id, exam_id),
            )
            row = cursor.fetchone()
            if row is None:
                conn.rollback()
                return None
            previous = dict(row)
            conn.execute(
                "DELETE FROM submissions WHERE student_id = ? AND exam_id = ?;",
                (student_id, exam_id),
            )
            conn.commit()
        self.log_event(
            "RESUBMISSION_ALLOWED", student_id, "",
            f"Teacher reopened exam {exam_id}; previous submission {previous['submission_id']} retained at {previous['storage_path']}"
        )
        return previous

    def record_submission(self, submission_id: str, student_id: str, exam_id: str,
                          original_filename: str, stored_filename: str,
                          storage_path: str, file_size: int, file_hash: str) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
        """
        Atomically records a submission enforcing one submission per student per exam.
        Returns: (success: bool, message: str, record: Optional[Dict])
        """
        utc_now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        status = "SUBMITTED"
        with self._get_connection() as conn:
            try:
                exam = conn.execute("SELECT session_id FROM exams WHERE exam_id = ?", (exam_id,)).fetchone()
                session_id = exam["session_id"] if exam else None
                cursor = conn.cursor()
                cursor.execute("""
                INSERT INTO submissions (
                    submission_id, student_id, exam_id, session_id, original_filename,
                    stored_filename, storage_path, file_size, file_hash_sha256,
                    submission_timestamp_utc, submission_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """, (
                    submission_id, student_id, exam_id, session_id, original_filename,
                    stored_filename, storage_path, file_size, file_hash,
                    utc_now, status
                ))
                conn.commit()

                # Fetch recorded entry
                cursor.execute("SELECT * FROM submissions WHERE submission_id = ?", (submission_id,))
                rec = dict(cursor.fetchone())
                return True, "Submission recorded successfully", rec
            except sqlite3.IntegrityError as err:
                conn.rollback()
                # Check if already submitted
                existing = self.get_submission(student_id, exam_id)
                if existing:
                    return False, f"Student {student_id} has already submitted for exam {exam_id}.", existing
                return False, f"Integrity error: {err}", None
            except Exception as exc:
                conn.rollback()
                return False, f"Database error: {exc}", None

    def list_submissions_for_exam(self, exam_id: str) -> List[Dict[str, Any]]:
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            SELECT s.*, e.exam_name 
            FROM submissions s
            LEFT JOIN exams e ON s.exam_id = e.exam_id
            WHERE s.exam_id = ?
            ORDER BY s.submission_timestamp_utc ASC;
            """, (exam_id,))
            return [dict(row) for row in cursor.fetchall()]

    def list_all_submissions(self) -> List[Dict[str, Any]]:
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("""
            SELECT s.*, e.exam_name 
            FROM submissions s
            LEFT JOIN exams e ON s.exam_id = e.exam_id
            ORDER BY s.submission_timestamp_utc DESC;
            """, ())
            return [dict(row) for row in cursor.fetchall()]

    def list_all_exams(self) -> List[Dict[str, Any]]:
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM exams ORDER BY created_at DESC;")
            return [dict(row) for row in cursor.fetchall()]

    def log_event(self, event_type: str, student_id: str = "", ip_address: str = "", details: str = ""):
        utc_now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        try:
            with self._get_connection() as conn:
                conn.execute("""
                INSERT INTO audit_logs (timestamp_utc, event_type, student_id, ip_address, details)
                VALUES (?, ?, ?, ?, ?);
                """, (utc_now, event_type, student_id, ip_address, details))
                conn.commit()
        except Exception:
            pass
