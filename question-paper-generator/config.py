"""
Central Configuration for SecureExam-LAN (VIT Vellore Question Paper Generator)
"""
import os
from typing import Dict, Any, List

# Default Paths
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(BASE_DIR, ".cache")
ASSETS_DIR = os.path.join(BASE_DIR, "assets")
OUTPUT_DIR = os.path.join(BASE_DIR, "generated_question_papers")
LEGACY_TEX_DIR = os.path.join(BASE_DIR, "generated_tex_files")
LEGACY_PDF_DIR = os.path.join(BASE_DIR, "pdf_question_papers")

# Ollama Model & Host Configuration
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
DEFAULT_MODEL = "qwen3-8b-gpu-full"

# Bloom's Taxonomy Definitions
BLOOM_LEVELS = {
    "BL1": "Remember",
    "BL2": "Understand",
    "BL3": "Apply",
    "BL4": "Analyse",
    "BL5": "Evaluate",
    "BL6": "Create"
}

# Standard Course Outcomes Defaults
DEFAULT_COURSE_OUTCOMES = [
    {"co": "CO1", "desc": "Remember and understand foundational principles and theoretical models."},
    {"co": "CO2", "desc": "Apply analytical methods and techniques to solve domain-specific problems."},
    {"co": "CO3", "desc": "Analyze system requirements, algorithms, and performance characteristics."},
    {"co": "CO4", "desc": "Design and evaluate robust solutions adhering to architectural constraints."},
    {"co": "CO5", "desc": "Formulate, synthesize, and create practical implementations for real-world scenarios."}
]

# Standard Subject-Specific Outcome Presets
SUBJECT_PRESETS = {
    "Computer Networks": {
        "course_code": "BCSE308L",
        "course_name": "Computer Networks",
        "school": "SCHOOL OF COMPUTER SCIENCE AND ENGINEERING",
        "outcomes": [
            {"co": "CO1", "desc": "Understand the architecture, layered models, and transmission media in computer networks."},
            {"co": "CO2", "desc": "Analyze data link layer framing, error control, and medium access protocols."},
            {"co": "CO3", "desc": "Implement routing algorithms, subnetting, and congestion control mechanisms at the network layer."},
            {"co": "CO4", "desc": "Evaluate transport layer protocols (TCP/UDP) and end-to-end reliability requirements."},
            {"co": "CO5", "desc": "Design network application layer services and assess network security protocols."}
        ]
    },
    "Database Systems": {
        "course_code": "BCSE302L",
        "course_name": "Database Systems",
        "school": "SCHOOL OF COMPUTER SCIENCE AND ENGINEERING",
        "outcomes": [
            {"co": "CO2", "desc": "Develop a database project depending on the business requirements, considering various design issues."},
            {"co": "CO3", "desc": "List the concepts of indexing and accessing methods."},
            {"co": "CO4", "desc": "Explain the concept of a database transaction processing and comprehend the concept of database facilities including concurrency control, backup and recovery."}
        ]
    },
    "Physics": {
        "course_code": "BPHY101L",
        "course_name": "Engineering Physics",
        "school": "SCHOOL OF ADVANCED SCIENCES",
        "outcomes": [
            {"co": "CO1", "desc": "Understand Newton's laws of motion, inertia, and force interactions."},
            {"co": "CO2", "desc": "Apply kinematic equations and solve 1D and 2D projectile motion problems."},
            {"co": "CO3", "desc": "Evaluate the work-energy theorem, potential energy, and power in mechanical systems."}
        ]
    }
}

# Assessment Type Presets and Specifications
ASSESSMENT_TYPE_CONFIGS: Dict[str, Dict[str, Any]] = {
    "CAT1": {
        "label": "Continuous Assessment Test 1 (CAT1)",
        "assessment_type": "CONTINUOUS ASSESSMENT TEST - I",
        "max_marks": 50,
        "num_questions": 5,
        "duration_minutes": 90,
        "difficulty_distribution": {
            "Easy": 2,
            "Medium": 2,
            "Higher Order Thinking (HOT)": 1
        }
    },
    "CAT2": {
        "label": "Continuous Assessment Test 2 (CAT2)",
        "assessment_type": "CONTINUOUS ASSESSMENT TEST - II",
        "max_marks": 50,
        "num_questions": 5,
        "duration_minutes": 90,
        "difficulty_distribution": {
            "Easy": 0,
            "Medium": 3,
            "Higher Order Thinking (HOT)": 2
        }
    },
    "FAT": {
        "label": "Final Assessment Test (FAT)",
        "assessment_type": "FINAL ASSESSMENT TEST (FAT)",
        "max_marks": 100,
        "num_questions": 10,
        "duration_minutes": 180,
        "difficulty_distribution": {
            "Easy": 4,
            "Medium": 4,
            "Higher Order Thinking (HOT)": 2
        }
    },
    "Quiz": {
        "label": "Quiz",
        "assessment_type": "QUIZ ASSESSMENT",
        "max_marks": 20,
        "num_questions": 4,
        "duration_minutes": 30,
        "difficulty_distribution": {
            "Easy": 2,
            "Medium": 2,
            "Higher Order Thinking (HOT)": 0
        }
    },
    "Case Study": {
        "label": "Case Study",
        "assessment_type": "CASE STUDY ASSESSMENT",
        "max_marks": 30,
        "num_questions": 3,
        "duration_minutes": 60,
        "difficulty_distribution": {
            "Easy": 0,
            "Medium": 1,
            "Higher Order Thinking (HOT)": 2
        }
    },
    "Custom": {
        "label": "Custom",
        "assessment_type": "CUSTOM EXAMINATION",
        "max_marks": 50,
        "num_questions": 5,
        "duration_minutes": 90,
        "difficulty_distribution": {
            "Easy": 1,
            "Medium": 3,
            "Higher Order Thinking (HOT)": 1
        }
    }
}

DEFAULT_ASSESSMENT_TYPE = "CAT2"

# Default Exam Paper Metadata (VIT Continuous Assessment Test Style)
DEFAULT_EXAM_CONFIG: Dict[str, Any] = {
    "institution": "Vellore Institute of Technology",
    "school": "SCHOOL OF COMPUTER SCIENCE AND ENGINEERING",
    "assessment_type_key": "CAT2",
    "assessment_type": ASSESSMENT_TYPE_CONFIGS["CAT2"]["assessment_type"],
    "semester": "FALL SEMESTER 2026-2027",
    "programme_branch": "B.Tech & CSE and all Specializations",
    "course_code": "BCSE308L",
    "course_name": "Computer Networks",
    "faculty_name": "Common to All",
    "class_number": "Common to All",
    "exam_date": "10.10.26 (02:00 PM - 03:30 PM)",
    "duration_minutes": 90,
    "max_marks": 50,
    "session": "AN1",
    "slot": "D1 + TD1",
    "reg_no_box": True,
    "general_instructions": [
        "Answer All Questions",
        "M - Max mark; CO - Course Outcome; BL - Blooms Taxonomy Level (1 - Remember, 2 - Understand, 3 - Apply, 4 - Analyse, 5 - Evaluate, 6 - Create)"
    ],
    "num_questions": 5,
    "marks_per_question": 10,
    "difficulty_distribution": {
        "Easy": 0,
        "Medium": 3,
        "Higher Order Thinking (HOT)": 2
    },
    "paper_sets": 1,
    "generate_answer_key": True
}
