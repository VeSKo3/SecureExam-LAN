"""Focused checks for independent paper-set distribution and authorized key release."""
import os
import sys
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "question-paper-generator"))

from generator import round_robin_set_index, student_facing_paper
from network_protocol import SecureExamServer


class DistributionTests(unittest.TestCase):
    def test_independent_question_set_student_counts(self):
        # Question counts do not participate in the assignment selector.
        scenarios = [(2, 3, 10), (10, 2, 5), (5, 5, 2), (3, 1, 10)]
        for question_count, set_count, student_count in scenarios:
            with self.subTest(questions=question_count, sets=set_count, students=student_count):
                assignment = [round_robin_set_index(i, set_count) for i in range(student_count)]
                self.assertEqual(len(assignment), student_count)
                self.assertTrue(all(0 <= set_id < set_count for set_id in assignment))
                self.assertEqual(set(assignment), set(range(min(set_count, student_count))))

    def test_student_paper_removes_teacher_only_question_metadata(self):
        paper = {"questions": [{"text": "Question", "difficulty": "Easy"}]}
        student_paper = student_facing_paper(paper)
        self.assertNotIn("difficulty", student_paper["questions"][0])
        self.assertEqual(paper["questions"][0]["difficulty"], "Easy")


class KeyReleaseTests(unittest.TestCase):
    def test_release_is_bound_to_live_student_and_ip_and_is_single_use(self):
        data_dir = tempfile.mkdtemp(prefix="secureexam_key_release_", dir=os.path.join(ROOT, "tmp"))
        server = SecureExamServer(data_dir=data_dir, log=lambda _message: None)
        event = threading.Event()
        server._pending_key_releases["eligible"] = {
            "ip_address": "127.0.0.1", "released": False, "event": event,
            "exam_id": "exam-1", "exam_name": "Exam", "connected_since": "now",
        }
        self.assertFalse(server.release_paper_key("unauthenticated", "127.0.0.1"))
        self.assertFalse(server.release_paper_key("eligible", "127.0.0.2"))
        self.assertTrue(server.release_paper_key("eligible", "127.0.0.1"))
        self.assertTrue(event.is_set())
        self.assertFalse(server.release_paper_key("eligible", "127.0.0.1"))


if __name__ == "__main__":
    unittest.main()
