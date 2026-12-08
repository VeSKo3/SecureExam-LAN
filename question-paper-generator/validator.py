"""
Examination Paper & Configuration Validator
Ensures mark totals, question schema, CO/BL mappings, difficulty distribution, and source grounding are sound.
"""
from typing import Dict, Any, List, Tuple
from config import BLOOM_LEVELS


class PaperValidator:
    """Validates configuration parameters and generated question data."""

    @staticmethod
    def validate_config(config: Dict[str, Any]) -> Tuple[bool, List[str]]:
        """
        Validates exam configuration inputs before generation.
        Checks maximum marks, question counts, difficulty distribution, and marks consistency.
        """
        errors = []
        max_marks = config.get("max_marks", 0)
        num_questions = config.get("num_questions", 0)
        paper_sets = config.get("paper_sets", 1)

        if not isinstance(max_marks, (int, float)) or max_marks <= 0:
            errors.append("Maximum marks must be a valid positive number.")
        if not isinstance(num_questions, int) or num_questions <= 0:
            errors.append("Number of questions must be a valid positive integer.")
        if not isinstance(paper_sets, int) or paper_sets <= 0:
            errors.append("Number of paper sets must be a positive integer.")

        if isinstance(num_questions, int) and isinstance(max_marks, (int, float)):
            if num_questions > max_marks:
                errors.append(f"Number of questions ({num_questions}) cannot exceed maximum marks ({max_marks}).")

        if not config.get("course_code"):
            errors.append("Course code cannot be blank.")
        if not config.get("course_name"):
            errors.append("Course name cannot be blank.")

        diff_dist = config.get("difficulty_distribution")
        if isinstance(diff_dist, dict):
            easy = diff_dist.get("Easy", 0)
            medium = diff_dist.get("Medium", 0)
            hot = diff_dist.get("Higher Order Thinking (HOT)", 0)
            for name, count in [("Easy", easy), ("Medium", medium), ("Higher Order Thinking (HOT)", hot)]:
                if not isinstance(count, int) or count < 0:
                    errors.append(f"{name} question count must be a non-negative integer.")
            dist_total = easy + medium + hot
            if isinstance(num_questions, int) and num_questions > 0 and dist_total != num_questions:
                errors.append(
                    f"Difficulty distribution total ({dist_total}) does not match total questions ({num_questions})."
                )

        return len(errors) == 0, errors

    @staticmethod
    def validate_generated_paper(paper_data: Dict[str, Any]) -> Tuple[bool, List[str], List[str]]:
        """
        Validates the generated paper questions against examination criteria.
        Checks:
        1. Sum of questions marks equals configured maximum marks.
        2. Subquestions marks sum up to parent question marks.
        3. Valid CO and BL format.
        4. Non-empty text.
        5. Valid source references.
        6. Consistent difficulty distribution against centralized configuration.
        """
        errors = []
        warnings = []

        config = paper_data.get("exam_config", {})
        expected_max_marks = config.get("max_marks", 50)
        questions = paper_data.get("questions", [])

        if not questions:
            return False, ["Paper contains no questions."], []

        total_marks = 0

        for q in questions:
            q_no = q.get("q_no")
            marks = q.get("marks", 0)
            text = q.get("text", "").strip()
            co = q.get("co", "").strip()
            bl = q.get("bl", "").strip()
            subquestions = q.get("subquestions", [])

            from generator import normalize_difficulty
            if normalize_difficulty(q.get("difficulty")) is None:
                errors.append(f"Question {q_no} needs a valid teacher difficulty classification before export.")

            if not text:
                errors.append(f"Question {q_no} has empty question text.")

            if marks <= 0:
                errors.append(f"Question {q_no} has invalid marks ({marks}).")
            total_marks += marks

            # Subquestion check
            if subquestions:
                sub_sum = sum(sq.get("marks", 0) for sq in subquestions)
                if sub_sum != marks:
                    errors.append(
                        f"Question {q_no}: Subquestions total ({sub_sum} marks) "
                        f"does not match question marks ({marks} marks)."
                    )

            # CO format check (e.g. CO1 .. CO6)
            if not co.startswith("CO"):
                warnings.append(f"Question {q_no}: CO '{co}' does not follow standard 'COx' format.")

            # BL format check (e.g. BL1 .. BL6)
            if bl not in BLOOM_LEVELS:
                warnings.append(f"Question {q_no}: Bloom level '{bl}' is not recognized in standard taxonomy.")

            # Source check
            source_pdf = q.get("source_pdf")
            if not source_pdf or source_pdf == "None":
                warnings.append(f"Question {q_no} lacks a specific source PDF reference.")

            if q.get("question_type") == "coding":
                spec = q.get("coding_spec") or {}
                for field in ("language", "input_format", "output_format"):
                    if not str(spec.get(field, "")).strip():
                        warnings.append(f"Question {q_no}: Coding requirements are missing '{field}'.")
                if not spec.get("sample_cases"):
                    warnings.append(f"Question {q_no}: Add at least one verified sample input/output case before final export.")
                else:
                    for case_no, case in enumerate(spec["sample_cases"], 1):
                        if not isinstance(case, dict) or not str(case.get("input", "")).strip() or not str(case.get("output", "")).strip():
                            warnings.append(f"Question {q_no}: Sample case {case_no} needs both input and output.")

        if total_marks != expected_max_marks:
            errors.append(
                f"Total marks mismatch: Sum of question marks is {total_marks}, "
                f"but configured maximum marks is {expected_max_marks}."
            )

        # Check difficulty distribution consistency if configured
        expected_dist = config.get("difficulty_distribution")
        if isinstance(expected_dist, dict):
            from generator import normalize_difficulty
            actual_counts = {"Easy": 0, "Medium": 0, "Higher Order Thinking (HOT)": 0}
            for q in questions:
                diff = normalize_difficulty(q.get("difficulty"))
                if diff in actual_counts:
                    actual_counts[diff] += 1

            for diff_key in ("Easy", "Medium", "Higher Order Thinking (HOT)"):
                exp_count = expected_dist.get(diff_key)
                if isinstance(exp_count, int) and actual_counts[diff_key] != exp_count:
                    warnings.append(
                        f"Difficulty distribution mismatch for '{diff_key}': "
                        f"Expected {exp_count}, but paper has {actual_counts[diff_key]}."
                    )

        is_valid = len(errors) == 0
        return is_valid, errors, warnings
