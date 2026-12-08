"""File locations shared by exam submission storage and teacher review."""
import hashlib
from pathlib import Path


def student_submission_folder(submissions_dir, student_id):
    readable_id = "".join(char for char in student_id if char.isascii() and (char.isalnum() or char in "_-"))
    suffix = hashlib.sha256(student_id.encode("utf-8")).hexdigest()[:12]
    return Path(submissions_dir) / f"student-{readable_id[:50]}-{suffix}"
