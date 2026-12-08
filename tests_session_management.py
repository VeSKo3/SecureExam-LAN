"""Database migration and session isolation tests."""
import os
import json
import sqlite3
import sys
import tempfile
import unittest

from common.database import SubmissionDB

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "question-paper-generator"))
from gui import SecureExamGUI
from session_storage import delete_managed_session


class SessionDatabaseTests(unittest.TestCase):
    def test_paper_generation_session_creation_uses_unique_stable_ids(self):
        with tempfile.TemporaryDirectory(prefix="session_generation_", dir=os.path.join(ROOT, "tmp")) as folder:
            sessions_root = os.path.join(folder, "sessions")
            gui = object.__new__(SecureExamGUI)
            gui._session_storage_dir = lambda: sessions_root
            gui._base_student_data_dir = lambda: folder
            gui.current_session_dir = None
            gui.current_session_id = None
            gui.current_exam_id = None

            config = {"course_code": "C1", "course_name": "Course", "session": "CAT", "paper_sets": 2}
            first = gui._create_exam_session(config)
            first_id = gui.current_session_id
            second = gui._create_exam_session(config)
            self.assertNotEqual(first_id, gui.current_session_id)
            self.assertNotEqual(first, second)
            with open(os.path.join(first, "session.json"), encoding="utf-8") as source:
                first_manifest = json.load(source)
            self.assertIn("Session - ", first_manifest["session_name"])
            self.assertEqual(first_manifest["session_id"], first_id)

    def test_legacy_database_migrates_without_losing_exam_data(self):
        with tempfile.TemporaryDirectory(prefix="session_migration_", dir=os.path.join(ROOT, "tmp")) as folder:
            db_path = os.path.join(folder, "legacy.db")
            conn = sqlite3.connect(db_path)
            conn.execute("CREATE TABLE exams (exam_id TEXT PRIMARY KEY, exam_name TEXT NOT NULL, course_code TEXT, exam_date TEXT, created_at TEXT NOT NULL)")
            conn.execute("INSERT INTO exams VALUES ('E1', 'Legacy Exam', 'C1', '', '2026-10-29T10:00:00+05:30')")
            conn.execute("CREATE TABLE submissions (submission_id TEXT PRIMARY KEY, student_id TEXT NOT NULL, exam_id TEXT NOT NULL, original_filename TEXT NOT NULL, stored_filename TEXT NOT NULL, storage_path TEXT NOT NULL, file_size INTEGER NOT NULL, file_hash_sha256 TEXT NOT NULL, submission_timestamp_utc TEXT NOT NULL, submission_status TEXT NOT NULL, UNIQUE(student_id, exam_id))")
            conn.commit()
            conn.close()

            db = SubmissionDB(db_path)
            exam = next(item for item in db.list_all_exams() if item["exam_id"] == "E1")
            self.assertEqual(exam["exam_name"], "Legacy Exam")
            self.assertIn("session_id", exam)
            self.assertEqual(db.list_all_submissions(), [])

    def test_session_rename_and_submission_session_relationship(self):
        with tempfile.TemporaryDirectory(prefix="session_data_", dir=os.path.join(ROOT, "tmp")) as folder:
            db = SubmissionDB(os.path.join(folder, "secureexam.db"))
            db.register_session("stable-id", "Session A", "2026-10-29T10:00:00+05:30")
            db.register_exam("exam-A", "Exam A", "C1", "", "stable-id")
            db.register_exam("exam-A", "Exam A", "C1", "")  # The server refreshes exam metadata on login.
            ok, _, record = db.record_submission("sub-A", "student-1", "exam-A", "answer.pdf", "answer.pdf", os.path.join(folder, "answer.pdf"), 10, "hash")
            self.assertTrue(ok)
            self.assertEqual(record["session_id"], "stable-id")
            self.assertTrue(db.rename_session("stable-id", "Renamed"))
            with db._get_connection() as conn:
                name = conn.execute("SELECT session_name FROM sessions WHERE session_id='stable-id'").fetchone()[0]
            self.assertEqual(name, "Renamed")

    def test_same_student_can_have_records_in_separate_session_databases(self):
        with tempfile.TemporaryDirectory(prefix="session_isolation_", dir=os.path.join(ROOT, "tmp")) as folder:
            for session_id in ("one", "two"):
                db = SubmissionDB(os.path.join(folder, session_id, "secureexam.db"))
                db.register_session(session_id, session_id, "now")
                db.register_exam("same-exam-id", session_id, "C1", "", session_id)
                ok, _, record = db.record_submission(f"sub-{session_id}", "student-1", "same-exam-id", "a.pdf", "a.pdf", "", 1, "hash")
                self.assertTrue(ok)
                self.assertEqual(record["session_id"], session_id)

    def test_session_deletion_removes_only_target_folder(self):
        with tempfile.TemporaryDirectory(prefix="session_delete_", dir=os.path.join(ROOT, "tmp")) as folder:
            root = os.path.join(folder, "sessions")
            first = os.path.join(root, "first")
            second = os.path.join(root, "second")
            os.makedirs(first)
            os.makedirs(second)
            with open(os.path.join(first, "question-paper.json"), "w", encoding="utf-8") as output:
                output.write("paper")
            with open(os.path.join(second, "answer.pdf"), "w", encoding="utf-8") as output:
                output.write("answer")
            delete_managed_session(root, first, "session-one")
            self.assertFalse(os.path.exists(first))
            self.assertTrue(os.path.isfile(os.path.join(second, "answer.pdf")))
            with self.assertRaises(ValueError):
                delete_managed_session(root, folder, "outside")


if __name__ == "__main__":
    unittest.main()
