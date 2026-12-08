import unittest
import sys
import os
import tkinter as tk

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "question-paper-generator"))
from config import ASSESSMENT_TYPE_CONFIGS, DEFAULT_EXAM_CONFIG
from validator import PaperValidator
from generator import QuestionGenerator, normalize_difficulty
from retriever import BM25Retriever
from gui import SecureExamGUI


class TestExamWorkflow(unittest.TestCase):
    def test_assessment_type_configs_defaults(self):
        # 1. CAT1
        cat1 = ASSESSMENT_TYPE_CONFIGS["CAT1"]
        self.assertEqual(cat1["max_marks"], 50)
        self.assertEqual(cat1["num_questions"], 5)
        self.assertEqual(cat1["difficulty_distribution"]["Easy"], 2)
        self.assertEqual(cat1["difficulty_distribution"]["Medium"], 2)
        self.assertEqual(cat1["difficulty_distribution"]["Higher Order Thinking (HOT)"], 1)

        # 2. CAT2
        cat2 = ASSESSMENT_TYPE_CONFIGS["CAT2"]
        self.assertEqual(cat2["max_marks"], 50)
        self.assertEqual(cat2["num_questions"], 5)
        self.assertEqual(cat2["difficulty_distribution"]["Easy"], 0)
        self.assertEqual(cat2["difficulty_distribution"]["Medium"], 3)
        self.assertEqual(cat2["difficulty_distribution"]["Higher Order Thinking (HOT)"], 2)

        # 3. FAT
        fat = ASSESSMENT_TYPE_CONFIGS["FAT"]
        self.assertEqual(fat["max_marks"], 100)
        self.assertEqual(fat["num_questions"], 10)
        self.assertEqual(fat["difficulty_distribution"]["Easy"], 4)
        self.assertEqual(fat["difficulty_distribution"]["Medium"], 4)
        self.assertEqual(fat["difficulty_distribution"]["Higher Order Thinking (HOT)"], 2)

        # 4. Quiz & Case Study & Custom exist
        self.assertIn("Quiz", ASSESSMENT_TYPE_CONFIGS)
        self.assertIn("Case Study", ASSESSMENT_TYPE_CONFIGS)
        self.assertIn("Custom", ASSESSMENT_TYPE_CONFIGS)

    def test_config_validation(self):
        # Valid config
        cfg = {
            "max_marks": 50,
            "num_questions": 5,
            "paper_sets": 1,
            "course_code": "BCSE308L",
            "course_name": "Computer Networks",
            "difficulty_distribution": {
                "Easy": 2,
                "Medium": 2,
                "Higher Order Thinking (HOT)": 1
            }
        }
        valid, errors = PaperValidator.validate_config(cfg)
        self.assertTrue(valid, f"Expected valid, got: {errors}")

        # Invalid difficulty distribution sum
        cfg_invalid_dist = dict(cfg)
        cfg_invalid_dist["difficulty_distribution"] = {
            "Easy": 1,
            "Medium": 1,
            "Higher Order Thinking (HOT)": 1
        }
        valid, errors = PaperValidator.validate_config(cfg_invalid_dist)
        self.assertFalse(valid)
        self.assertTrue(any("does not match total questions" in e for e in errors))

        # Invalid negative marks or counts
        cfg_neg = dict(cfg)
        cfg_neg["max_marks"] = -5
        valid, errors = PaperValidator.validate_config(cfg_neg)
        self.assertFalse(valid)

    def test_generator_respects_difficulty_and_marks(self):
        retriever = BM25Retriever([])
        gen = QuestionGenerator(retriever)
        cfg = {
            "max_marks": 50,
            "num_questions": 5,
            "course_name": "Computer Networks",
            "difficulty_distribution": {
                "Easy": 2,
                "Medium": 2,
                "Higher Order Thinking (HOT)": 1
            },
            "per_question_marks": [10, 10, 10, 10, 10]
        }
        paper = gen.generate_full_paper(cfg, ["Topic 1", "Topic 2"])
        questions = paper["questions"]
        self.assertEqual(len(questions), 5)
        self.assertEqual(sum(q["marks"] for q in questions), 50)

        difficulties = [q["difficulty"] for q in questions]
        self.assertEqual(difficulties.count("Easy"), 2)
        self.assertEqual(difficulties.count("Medium"), 2)
        self.assertEqual(difficulties.count("Higher Order Thinking (HOT)"), 1)

    def test_gui_assessment_type_switching_and_editing(self):
        root = tk.Tk()
        root.withdraw()
        try:
            gui = SecureExamGUI(root)
            # Default is CAT2
            self.assertEqual(gui.var_assessment_type_key.get(), "CAT2")
            self.assertEqual(gui.meta_fields["max_marks"].get(), "50")
            self.assertEqual(gui.var_num_q.get(), "5")
            self.assertEqual(gui.var_diff_easy.get(), "0")
            self.assertEqual(gui.var_diff_med.get(), "3")
            self.assertEqual(gui.var_diff_hot.get(), "2")

            # Switch to CAT1
            gui.var_assessment_type_key.set("CAT1")
            gui._on_assessment_type_selected()
            self.assertEqual(gui.meta_fields["max_marks"].get(), "50")
            self.assertEqual(gui.var_num_q.get(), "5")
            self.assertEqual(gui.var_diff_easy.get(), "2")
            self.assertEqual(gui.var_diff_med.get(), "2")
            self.assertEqual(gui.var_diff_hot.get(), "1")

            # Switch to FAT
            gui.var_assessment_type_key.set("FAT")
            gui._on_assessment_type_selected()
            self.assertEqual(gui.meta_fields["max_marks"].get(), "100")
            self.assertEqual(gui.var_num_q.get(), "10")
            self.assertEqual(gui.var_diff_easy.get(), "4")
            self.assertEqual(gui.var_diff_med.get(), "4")
            self.assertEqual(gui.var_diff_hot.get(), "2")

            # Edit difficulty distribution without breaking selected assessment type
            gui.var_diff_easy.set("3")
            gui.var_diff_med.set("5")
            gui.var_diff_hot.set("2")
            gui._validate_and_update_diff_status()
            self.assertIn("User-modified", gui.lbl_diff_status.cget("text"))

            # Switch to Custom
            gui.var_assessment_type_key.set("Custom")
            gui._on_assessment_type_selected()
            collected = gui._collect_config()
            self.assertEqual(collected["assessment_type_key"], "Custom")
            self.assertEqual(collected["difficulty_distribution"]["Easy"], 1)

            # Check Question Review has no difficulty dropdown editor
            self.assertFalse(hasattr(gui, "var_edit_difficulty"))
            self.assertTrue(hasattr(gui, "lbl_review_difficulty"))
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
