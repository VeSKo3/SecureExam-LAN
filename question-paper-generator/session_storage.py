"""Filesystem helpers for isolated examination session storage."""
import os
import shutil
import uuid


def delete_managed_session(sessions_root: str, session_path: str, session_id: str) -> None:
    """Atomically hide a managed session before recursively removing its contents."""
    root = os.path.abspath(sessions_root)
    target = os.path.abspath(session_path)
    if os.path.commonpath([root, target]) != root or target == root:
        raise ValueError("The selected session path is outside the managed session directory.")
    tombstone = os.path.join(root, f".deleting-{session_id}-{uuid.uuid4().hex[:8]}")
    os.replace(target, tombstone)
    shutil.rmtree(tombstone)
