"""
Question Generation Engine
Grounds prompts in retrieved PDF chunks, enforces structured JSON output,
communicates with local Ollama (qwen3:8b), handles retries and repairs,
and provides offline simulation fallback for testing.
"""
import copy
import json
import os
import re
from decimal import Decimal
from typing import List, Dict, Any, Optional, Tuple
import ollama

from config import OLLAMA_HOST, DEFAULT_MODEL, BLOOM_LEVELS
from retriever import BM25Retriever

DIFFICULTY_LEVELS = ("Easy", "Medium", "Higher Order Thinking (HOT)")


def normalize_difficulty(value: Any) -> Optional[str]:
    """Return the canonical teacher difficulty, or None when it needs review."""
    if not isinstance(value, str):
        return None
    aliases = {"easy": "Easy", "medium": "Medium", "hot": "Higher Order Thinking (HOT)",
               "higher order thinking": "Higher Order Thinking (HOT)",
               "higher order thinking (hot)": "Higher Order Thinking (HOT)"}
    return aliases.get(value.strip().lower())


def student_facing_paper(paper_data: Dict[str, Any]) -> Dict[str, Any]:
    """Copy a paper while removing teacher-only question difficulty metadata."""
    student_paper = json.loads(json.dumps(paper_data))
    for question in student_paper.get("questions", []):
        question.pop("difficulty", None)
    return student_paper


def round_robin_set_index(student_index: int, set_count: int) -> int:
    """Return the zero-based paper-set slot for a student, reusing sets as needed."""
    if student_index < 0 or set_count <= 0:
        raise ValueError("student_index must be non-negative and set_count must be positive")
    return student_index % set_count


def question_prompt(question):
    """Only include material the student can see when comparing two questions."""
    return "\n".join([question["text"], *(part["text"] for part in question.get("subquestions", []))])


def prompt_signature(text):
    return " ".join(re.findall(r"\w+", text.casefold()))


class OllamaServiceError(Exception):
    """Raised when Ollama connection or inference fails."""
    pass


def extract_json_from_response(text: str) -> Optional[Dict[str, Any]]:
    """
    Extracts and parses JSON object from model response, handling
    markdown fences, trailing commas, or preliminary thinking tokens.
    """
    if not text:
        return None

    # Strip thinking tags if model outputs <think>...</think>
    text = re.sub(r'<think>.*?</think>', '', text, flags=re.DOTALL)

    # Strip markdown code blocks
    text = re.sub(r'^```json\s*', '', text, flags=re.MULTILINE)
    text = re.sub(r'^```\s*', '', text, flags=re.MULTILINE)
    text = re.sub(r'```$', '', text, flags=re.MULTILINE)
    text = text.strip()

    # Attempt direct json load
    try:
        return json.loads(text)
    except Exception:
        pass

    # Try extracting outermost JSON object {...}
    match = re.search(r'(\{[\s\S]*\})', text)
    if match:
        candidate = match.group(1)
        try:
            return json.loads(candidate)
        except Exception:
            # Clean trailing commas: ,} -> } and ,] -> ]
            cleaned = re.sub(r',\s*\}', '}', candidate)
            cleaned = re.sub(r',\s*\]', ']', cleaned)
            try:
                return json.loads(cleaned)
            except Exception:
                pass

    return None


class QuestionGenerator:
    """Manages prompt engineering, retrieval context injection, and generation via Ollama."""

    def __init__(
        self,
        retriever: BM25Retriever,
        model_name: str = DEFAULT_MODEL,
        host: str = OLLAMA_HOST,
        temperature: float = 0.25
    ):
        self.retriever = retriever
        self.model_name = model_name
        self.host = host
        self.temperature = temperature
        self.client = ollama.Client(host=self.host)

    def check_ollama_available(self) -> Tuple[bool, str]:
        """Checks if local Ollama daemon is reachable and whether model exists."""
        try:
            models_info = self.client.list()
            # models_info is typically a ListResponse with 'models'
            available_models = []
            if hasattr(models_info, "models"):
                available_models = [m.model for m in models_info.models]
            elif isinstance(models_info, dict) and "models" in models_info:
                available_models = [m.get("name", "") for m in models_info["models"]]

            has_model = any(self.model_name.lower() in m.lower() for m in available_models)
            if not has_model:
                return False, (
                    f"Ollama server is running at {self.host}, but model '{self.model_name}' "
                    f"is not installed. Please run: 'ollama pull {self.model_name}'"
                )
            return True, f"Ollama is online with model '{self.model_name}'."
        except Exception as e:
            return False, (
                f"Cannot connect to Ollama at {self.host}. "
                "Ensure Ollama is started locally (`ollama serve`). Error details: " + str(e)
            )

    def generate_single_question(
        self,
        q_no: int,
        topic: str,
        target_marks: int,
        co: str,
        bl: str,
        question_type: str = "analytical",
        subject: str = "Computer Networks",
        programming_language: str = "Python 3",
        target_difficulty: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Generates a single question grounded in relevant chunks for the given topic.
        Supports both sub-question division (e.g. a: 4m, b: 6m) or single 10m questions.
        """
        target_diff_normalized = normalize_difficulty(target_difficulty) if target_difficulty else None

        # Retrieve context chunks
        chunks = self.retriever.retrieve(f"{subject} {topic}", top_k=4)
        if not chunks:
            # Fallback search with just topic
            chunks = self.retriever.retrieve(topic, top_k=3)

        context_blocks = []
        source_pdf = "Reference Material"
        source_pages = []
        source_snippet = ""

        if chunks:
            source_pdf = chunks[0]["doc_name"]
            source_pages = sorted(list({c["page_num"] for c in chunks}))
            source_snippet = chunks[0]["text"][:250] + "..."
            for i, c in enumerate(chunks):
                context_blocks.append(
                    f"[Document: {c['doc_name']} | Page {c['page_num']}]\n{c['text']}"
                )
        else:
            context_blocks.append("[No specific chunks matched. Use domain principles.]")

        context_str = "\n\n".join(context_blocks)

        system_prompt = (
            "You are an expert university professor setting a Continuous Assessment Test paper "
            "for Vellore Institute of Technology (VIT). "
            "You MUST ground all technical concepts, formulas, equations, and facts strictly in "
            "the provided reference material excerpts. Do NOT hallucinate unsupported facts.\n"
            "Return ONLY a valid JSON object matching the requested schema."
        )

        sub_instructions = (
            f"If target marks is 10, split into two realistic sub-questions:\n"
            f"- Subquestion (a): 4 marks\n"
            f"- Subquestion (b): 6 marks\n"
            f"Or provide a unified 10-mark problem with (a) and (b) parts.\n"
            f"Ensure sum of subquestions equals exactly {target_marks} marks."
        ) if target_marks >= 8 else f"Single question carrying {target_marks} marks."

        if question_type == "coding":
            sub_instructions = f"Create one coding problem worth exactly {target_marks} marks; avoid subquestions unless required to define the task."
            type_instructions = (
                f"Create a programming problem to be solved in {programming_language}. The prompt must clearly state "
                "the task, input format, output format, constraints, and at least one concrete sample input/output pair. "
                "Keep the problem grounded in the supplied material. In coding_spec, include language, input_format, "
                "output_format, constraints (array of strings), sample_cases (array of objects with input and output), "
                "and starter_code (string, which may be empty). The answer must include a correct complete solution in "
                f"{programming_language}, algorithm explanation, edge cases, and time/space complexity. Do not put code "
                "inside the question text; put starter code in coding_spec. Use no subquestions unless they are truly needed."
            )
            coding_schema = (
                f'"coding_spec": {{"language": "{programming_language}", "input_format": "...", "output_format": "...", '
                '"constraints": ["..."], "sample_cases": [{"input": "...", "output": "..."}], "starter_code": ""},'
            )
        else:
            type_instructions = "Set coding_spec to null. Follow the selected academic question type."
            coding_schema = '"coding_spec": null,'

        # Explicit cognitive complexity and difficulty guidelines for the model prompt
        difficulty_meter_guidelines = {
            "Easy": (
                "COGNITIVE DIFFICULTY LEVEL: Easy (Recall / Definition / Direct Understanding)\n"
                "- Focus on direct definitions, fundamental laws, straightforward explanations, or standard single-step formulas.\n"
                "- Avoid complex layered scenarios, edge-case evaluations, or lengthy multi-stage deductions.\n"
                "- The cognitive complexity must match recall and basic conceptual comprehension."
            ),
            "Medium": (
                "COGNITIVE DIFFICULTY LEVEL: Medium (Application / Multi-Step Reasoning)\n"
                "- Focus on application of concepts, multi-step numerical calculations, comparative analyses, or standard algorithmic design.\n"
                "- Require the student to combine multiple principles from the excerpt to reach the solution."
            ),
            "Higher Order Thinking (HOT)": (
                "COGNITIVE DIFFICULTY LEVEL: Higher Order Thinking (HOT) (Analysis / Evaluation / Synthesis / Complex Problem-Solving)\n"
                "- Present an advanced design challenge, case scenario, system failure/trade-off analysis, or open-ended synthesis.\n"
                "- Require deep critical thinking, performance optimization, mathematical derivation under constraints, or novel application of theory."
            )
        }
        diff_meter_text = difficulty_meter_guidelines.get(
            target_diff_normalized,
            "COGNITIVE DIFFICULTY LEVEL: Balanced (Select Easy, Medium, or Higher Order Thinking based on cognitive depth)."
        )

        user_prompt = f"""
Subject: {subject}
Topic: {topic}
Question Number: {q_no}
Target Marks: {target_marks}
Course Outcome: {co}
Bloom's Taxonomy Level: {bl} ({BLOOM_LEVELS.get(bl, '')})
Question Type: {question_type}
Programming Language: {programming_language if question_type == "coding" else "Not applicable"}
Target Difficulty: {target_diff_normalized or "Any appropriate difficulty"}

DIFFICULTY METER SPECIFICATION:
{diff_meter_text}

REFERENCE MATERIAL EXCERPTS:
\"\"\"
{context_str}
\"\"\"

INSTRUCTIONS:
1. Ground the question strictly in the excerpts above.
2. Formulate the problem statement specifically to match the TARGET DIFFICULTY LEVEL above.
3. {type_instructions}
4. {sub_instructions}
5. Include numerical values, scenarios, or clear problem parameters where appropriate.
6. Output MUST be a single JSON object with this exact structure:
{{
  "q_no": {q_no},
  "text": "Detailed context or problem statement introducing the question...",
  "subquestions": [
    {{"sub_id": "a", "text": "Specific sub-question prompt...", "marks": {4 if target_marks == 10 else target_marks}}},
    {{"sub_id": "b", "text": "Specific sub-question prompt...", "marks": {6 if target_marks == 10 else 0}}}
  ],
  "marks": {target_marks},
  "co": "{co}",
  "bl": "{bl}",
  "question_type": "{question_type}",
  {coding_schema}
  "difficulty": "{target_diff_normalized if target_diff_normalized else 'Easy / Medium / Higher Order Thinking (HOT)'}",
  "source_pdf": "{source_pdf}",
  "source_pages": {source_pages if source_pages else [1]},
  "source_snippet": "{source_snippet.replace('"', '')}",
  "answer": "Complete step-by-step solution, equations, calculations, or expected marking breakdown."
}}
"""
        is_online, _ = self.check_ollama_available()

        if is_online:
            for attempt in range(3):
                try:
                    response = self.client.chat(
                        model=self.model_name,
                        messages=[
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt}
                        ],
                        options={"temperature": self.temperature}
                    )
                    raw_text = response['message']['content']
                    parsed = extract_json_from_response(raw_text)
                    if parsed and "text" in parsed and "marks" in parsed:
                        difficulty = normalize_difficulty(parsed.get("difficulty"))
                        if target_diff_normalized:
                            difficulty = target_diff_normalized
                        elif difficulty is None:
                            # Retry rather than silently inventing a classification.
                            continue
                        parsed["difficulty"] = difficulty
                        # Normalize fields
                        parsed["q_no"] = q_no
                        parsed["marks"] = target_marks
                        parsed["co"] = co
                        parsed["bl"] = bl
                        parsed["source_pdf"] = source_pdf
                        parsed["source_pages"] = source_pages or [1]
                        parsed["source_snippet"] = source_snippet
                        parsed["question_type"] = question_type
                        if question_type == "coding":
                            spec = parsed.get("coding_spec") or {}
                            if not isinstance(spec, dict):
                                spec = {}
                            spec.setdefault("language", programming_language)
                            spec.setdefault("input_format", "")
                            spec.setdefault("output_format", "")
                            if not isinstance(spec.get("constraints"), list):
                                spec["constraints"] = [str(spec["constraints"])] if spec.get("constraints") else []
                            if not isinstance(spec.get("sample_cases"), list):
                                spec["sample_cases"] = []
                            spec["sample_cases"] = [case for case in spec["sample_cases"] if isinstance(case, dict)]
                            spec.setdefault("starter_code", "")
                            parsed["coding_spec"] = spec
                        else:
                            parsed["coding_spec"] = None
                        if "subquestions" not in parsed or not parsed["subquestions"]:
                            parsed["subquestions"] = []
                        return parsed
                except Exception:
                    pass

        # Offline / deterministic fallback grounded directly in the retrieved chunk
        return self._generate_grounded_fallback_question(
            q_no, topic, target_marks, co, bl, question_type, subject, chunks, programming_language,
            target_difficulty=target_diff_normalized
        )

    def _generate_grounded_fallback_question(
        self,
        q_no: int,
        topic: str,
        marks: int,
        co: str,
        bl: str,
        question_type: str,
        subject: str,
        chunks: List[Dict[str, Any]],
        programming_language: str = "Python 3",
        target_difficulty: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Generates a high-quality question directly grounded in retrieved chunk excerpts
        when Ollama is unavailable or in offline testing mode.
        """
        source_pdf = chunks[0]["doc_name"] if chunks else "Reference_Materials.pdf"
        source_pages = [chunks[0]["page_num"]] if chunks else [1]
        snippet = chunks[0]["text"] if chunks else f"Fundamental principles of {topic}."

        # Extract technical keywords from snippet
        sentences = [s.strip() for s in snippet.split(".") if len(s.strip()) > 20]
        core_sentence = sentences[0] if sentences else f"Concepts regarding {topic}"

        coding_spec = None
        if question_type == "coding":
            subquestions = []
            main_text = (
                f"Write a {programming_language} program demonstrating the principles of {topic} described in the "
                f"reference excerpt: '{core_sentence[:160]}'. Define a suitable input representation, implement the "
                "required processing, and print the result in the stated format. State any assumptions you make."
            )
            coding_spec = {
                "language": programming_language,
                "input_format": "Specify the input values and their order based on the chosen problem representation.",
                "output_format": "Print the computed result clearly to standard output.",
                "constraints": ["Do not hard-code the result", "Handle valid boundary inputs"],
                "sample_cases": [],
                "starter_code": ""
            }
            answer = (
                "Offline coding-question draft: define and verify a concrete input/output example against the reference "
                "material before final use. Include the algorithm, a complete " + programming_language + " solution, "
                "edge-case handling, and time/space complexity."
            )
        elif marks == 10:
            subquestions = [
                {
                    "sub_id": "a",
                    "text": f"Define the core theoretical principles of {topic}. Analyze how {core_sentence[:80]} operates under standard operational constraints.",
                    "marks": 4
                },
                {
                    "sub_id": "b",
                    "text": f"Consider a practical scenario requiring the implementation of {topic}. Formulate the governing mathematical equations or structural algorithms, and compute the resulting performance metrics based on the provided reference specifications.",
                    "marks": 6
                }
            ]
            main_text = (
                f"An engineering system relies on {topic} as detailed in the course literature. "
                f"Given the reference specification that '{core_sentence[:120]}', evaluate the following tasks:"
            )
        else:
            subquestions = []
            main_text = (
                f"Analyze the design and operational characteristics of {topic}. "
                f"Referencing the principle that '{core_sentence[:120]}', explain the systematic procedure and derive the governing formulation."
            )

        if question_type != "coding":
            answer = (
                f"Step 1: State the definitions and foundational governing equations from {source_pdf}.\n"
                f"Step 2: Apply the analytical steps corresponding to {topic}.\n"
                f"Step 3: Evaluate edge cases and state numerical/algorithmic results clearly."
            )

        return {
            "q_no": q_no,
            "text": main_text,
            "subquestions": subquestions,
            "marks": marks,
            "co": co,
            "bl": bl,
            "question_type": question_type,
            "coding_spec": coding_spec,
            "difficulty": target_difficulty or "Medium",
            "source_pdf": source_pdf,
            "source_pages": source_pages,
            "source_snippet": snippet[:200] + "...",
            "answer": answer
        }

    def generate_full_paper(
        self,
        exam_config: Dict[str, Any],
        syllabus_topics: List[str],
        progress_callback=None
    ) -> Dict[str, Any]:
        """
        Generates a complete examination paper consisting of structured questions
        grounded in the reference PDFs according to the academic configuration.
        Respects the difficulty distribution and explicit per-question marks if configured.
        """
        num_questions = exam_config.get("num_questions", 5)
        max_marks = exam_config.get("max_marks", 50)
        subject = exam_config.get("course_name", "Computer Networks")
        selected_type = exam_config.get("question_type", "Mixed Comprehensive")
        type_mapping = {
            "Analytical & Problem Solving": "analytical",
            "Conceptual": "conceptual",
            "Numerical": "numerical",
            "Case-Based": "case-based",
            "Coding / Programming": "coding",
            "Mixed Comprehensive": "mixed"
        }
        normalized_type = type_mapping.get(selected_type, selected_type.lower())

        # Distribute marks: support explicit per_question_marks list or compute integer partition
        configured_marks_list = exam_config.get("per_question_marks")
        if (
            isinstance(configured_marks_list, list)
            and len(configured_marks_list) == num_questions
            and all(isinstance(m, int) and m > 0 for m in configured_marks_list)
            and sum(configured_marks_list) == max_marks
        ):
            question_marks = list(configured_marks_list)
        else:
            marks_per_q = max_marks // num_questions
            remainder = max_marks % num_questions
            question_marks = [marks_per_q + (remainder if i == num_questions else 0) for i in range(1, num_questions + 1)]

        # Prepare difficulty sequence from centralized distribution
        diff_dist = exam_config.get("difficulty_distribution")
        difficulties: List[str] = []
        if isinstance(diff_dist, dict):
            for level in ("Easy", "Medium", "Higher Order Thinking (HOT)"):
                cnt = diff_dist.get(level, 0)
                if isinstance(cnt, int) and cnt > 0:
                    difficulties.extend([level] * cnt)

        # Pad or trim if distribution size differs from num_questions
        while len(difficulties) < num_questions:
            difficulties.append("Medium")
        if len(difficulties) > num_questions:
            difficulties = difficulties[:num_questions]

        # Map COs and BL levels systematically
        co_list = ["CO2", "CO3", "CO4", "CO5"]
        bl_list = ["BL3", "BL3", "BL3", "BL4", "BL4"]

        questions = []
        for i in range(1, num_questions + 1):
            if progress_callback:
                progress_callback(i, num_questions, f"Generating Question {i} of {num_questions}...")

            q_marks = question_marks[i - 1]
            q_diff = difficulties[i - 1]
            topic = syllabus_topics[(i - 1) % len(syllabus_topics)] if syllabus_topics else f"Topic {i}"
            co = co_list[(i - 1) % len(co_list)]
            bl = bl_list[(i - 1) % len(bl_list)]

            q_data = self.generate_single_question(
                q_no=i,
                topic=topic,
                target_marks=q_marks,
                co=co,
                bl=bl,
                question_type=("analytical" if i > 2 else "conceptual") if normalized_type == "mixed" else normalized_type,
                subject=subject,
                programming_language=exam_config.get("programming_language", "Python 3"),
                target_difficulty=q_diff
            )
            q_data["topic"] = topic
            questions.append(q_data)

        return {
            "exam_config": exam_config,
            "questions": questions,
            "total_marks": sum(q["marks"] for q in questions)
        }

    def generate_paper_sets(self, paper, count, progress=None):
        """Create distinct sets without moving topics to a different question number."""
        variants = [copy.deepcopy(paper)]
        if count == 1:
            return variants
        candidates = sorted(
            range(len(paper["questions"])),
            key=lambda i: {"numerical": 0, "coding": 2}.get(paper["questions"][i].get("question_type"), 1),
        )
        if not candidates:
            raise ValueError("The paper needs at least one question before sets can be created.")
        online, _ = self.check_ollama_available()
        if not online:
            raise ValueError("Start Ollama and load the configured model to generate multiple question sets.")

        used = {i: [question_prompt(paper["questions"][i])] for i in candidates}
        for number in range(2, count + 1):
            if progress:
                progress(number, count)
            for i in candidates:
                question = self._generate_set_variant(paper["questions"][i], used[i])
                if question is not None:
                    variant = copy.deepcopy(paper)
                    variant["questions"][i] = question
                    variants.append(variant)
                    used[i].append(question_prompt(question))
                    break
            else:
                raise ValueError(f"Could not generate a distinct question for SET-{number}. Review the base paper or request fewer sets.")
        return variants

    def _generate_set_variant(self, base, used_prompts):
        parts = base.get("subquestions", [])
        numerical = base.get("question_type") == "numerical"
        coding_spec = base.get("coding_spec")
        number_pattern = r"(?<![\w.])[-+]?(?:\d+\.\d+|\d+)(?!\d|\.\d)"
        original = question_prompt(base)
        original_numbers = re.findall(number_pattern, original)
        numeric_template = numerical and bool(original_numbers)
        instruction = (
            "Keep the exact wording in every prompt. Change only one or more given numerical values. "
            "Keep all units, formulas, notation, and requested outputs identical."
            if numeric_template else
            "Keep the same topic, scenario, method, difficulty and requested outputs. "
            "Vary a concrete input, example or condition so the solution changes. Do not simply paraphrase."
        )
        request = {
            "topic": base.get("topic", ""),
            "question": base["text"],
            "parts": [part["text"] for part in parts],
            "original_solution": base.get("answer", ""),
            "used_prompts": used_prompts,
        }
        response_schema = "Return JSON with text, subquestions (an ordered array of strings matching the original part count), and answer."
        if coding_spec:
            request["coding_spec"] = coding_spec
            response_schema += (
                " Also return coding_spec with the same keys and programming language. Update constraints, "
                "sample_cases and starter_code as needed so that they agree with the new task."
            )
        for _ in range(3):
            try:
                response = self.client.chat(model=self.model_name, messages=[
                    {"role": "system", "content": instruction + " Recalculate the complete solution. " + response_schema},
                    {"role": "user", "content": json.dumps(request, ensure_ascii=False)},
                ], format="json", stream=False)
                data = extract_json_from_response(response["message"]["content"])
            except (ollama.ResponseError, OSError, ValueError, KeyError):
                continue
            if not isinstance(data, dict):
                continue
            text, texts, answer = data.get("text"), data.get("subquestions"), data.get("answer")
            if not isinstance(text, str) or not text.strip() or not isinstance(answer, str) or not answer.strip():
                continue
            if not isinstance(texts, list) or len(texts) != len(parts) or any(
                not isinstance(part, str) or not part.strip() for part in texts
            ):
                continue
            candidate = copy.deepcopy(base)
            candidate["text"] = text.strip()
            candidate["answer"] = answer.strip()
            if coding_spec:
                spec = data.get("coding_spec")
                if not isinstance(spec, dict) or spec.keys() != coding_spec.keys():
                    continue
                if spec.get("language") != coding_spec.get("language"):
                    continue
                if not all(isinstance(spec.get(key), str) for key in ("input_format", "output_format", "starter_code")):
                    continue
                constraints, samples = spec.get("constraints"), spec.get("sample_cases")
                if not isinstance(constraints, list) or not all(isinstance(rule, str) for rule in constraints):
                    continue
                if not isinstance(samples, list) or not samples or not all(
                    isinstance(case, dict) and isinstance(case.get("input"), str) and isinstance(case.get("output"), str)
                    for case in samples
                ):
                    continue
                candidate["coding_spec"] = spec
            for part, content in zip(candidate.get("subquestions", []), texts):
                part["text"] = content.strip()
            prompt = question_prompt(candidate)
            if prompt_signature(answer) == prompt_signature(base.get("answer") or ""):
                continue
            if numeric_template:
                if re.sub(number_pattern, "#", prompt) != re.sub(number_pattern, "#", original):
                    continue
                values = [Decimal(value) for value in re.findall(number_pattern, prompt)]
                if any(values == [Decimal(value) for value in re.findall(number_pattern, old)] for old in used_prompts):
                    continue
            elif any(prompt_signature(prompt) == prompt_signature(old) for old in used_prompts):
                continue
            return candidate
        return None
