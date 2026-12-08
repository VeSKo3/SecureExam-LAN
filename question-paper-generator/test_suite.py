"""
SecureExam-LAN Comprehensive Acceptance & Verification Test Suite
Executes Test A through Test H according to specification.
"""
import os
import sys
import json
from pathlib import Path

# Add project root to path
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PROJECT_ROOT)

from pdf_processor import PDFProcessor
from retriever import BM25Retriever
from generator import QuestionGenerator
from validator import PaperValidator
from renderer_pdf import VITPaperPDFRenderer
from renderer_latex import VITLatexRenderer
from config import DEFAULT_EXAM_CONFIG, OUTPUT_DIR, SUBJECT_PRESETS
import main as legacy_main


def run_all_tests():
    print("=" * 70)
    print("RUNNING SECUREEXAM-LAN ACCEPTANCE TEST SUITE")
    print("=" * 70)
    test_results = {}

    # -------------------------------------------------------------------------
    # TEST A: Multiple reference PDFs
    # -------------------------------------------------------------------------
    print("\n[TEST A] Ingesting Multiple Reference PDFs (Physics: 3 PDFs)...")
    physics_dir = os.path.join(PROJECT_ROOT, "sample_reference_materials", "Physics")
    processor = PDFProcessor()
    res_a = processor.process_folder(physics_dir)

    print(f"  Discovered: {res_a['total_discovered']}")
    print(f"  Processed: {res_a['success_count']}")
    print(f"  Failed: {res_a['failed_count']}")
    print(f"  Total Chunks: {len(res_a['chunks'])}")

    has_filenames = all(c.doc_name in ["Unit_1_Mechanics.pdf", "Unit_2_Kinematics.pdf", "Unit_3_Work_and_Energy.pdf"] for c in res_a["chunks"])
    has_pages = all(c.page_num >= 1 for c in res_a["chunks"])

    test_a_passed = (res_a['total_discovered'] >= 3 and res_a['success_count'] == 3 and has_filenames and has_pages)
    test_results["Test A (Multiple Reference PDFs)"] = "PASSED" if test_a_passed else "FAILED"
    print(f"  -> Result: {test_results['Test A (Multiple Reference PDFs)']}")

    # -------------------------------------------------------------------------
    # TEST B: Subject-specific generation (Physics & Computer Networks)
    # -------------------------------------------------------------------------
    print("\n[TEST B] Generating Subject-Specific Papers...")
    # 1. Physics
    retriever_physics = BM25Retriever(res_a["chunks"])
    gen_physics = QuestionGenerator(retriever_physics)
    config_physics = dict(DEFAULT_EXAM_CONFIG)
    config_physics.update({
        "course_name": "Engineering Physics",
        "course_code": "BPHY101L",
        "school": "SCHOOL OF ADVANCED SCIENCES",
        "max_marks": 50,
        "num_questions": 5
    })
    physics_topics = [
        "Newton Laws of Motion",
        "Kinematics and Projectile Motion",
        "Work-Energy Theorem",
        "Friction and Normal Force",
        "Conservation of Mechanical Energy"
    ]
    paper_physics = gen_physics.generate_full_paper(config_physics, physics_topics)

    # Check that Physics questions do NOT mention database or network protocols
    physics_texts = " ".join([q["text"] for q in paper_physics["questions"]]).lower()
    no_networks_in_physics = ("tcp" not in physics_texts and "database" not in physics_texts and "sql" not in physics_texts)
    has_physics_terms = ("motion" in physics_texts or "energy" in physics_texts or "newton" in physics_texts or "friction" in physics_texts)

    # 2. Computer Networks
    cn_dir = os.path.join(PROJECT_ROOT, "sample_reference_materials", "Computer_Networks")
    res_cn = processor.process_folder(cn_dir)
    retriever_cn = BM25Retriever(res_cn["chunks"])
    gen_cn = QuestionGenerator(retriever_cn)
    config_cn = dict(DEFAULT_EXAM_CONFIG)
    config_cn.update({
        "course_name": "Computer Networks",
        "course_code": "BCSE308L",
        "max_marks": 50,
        "num_questions": 5
    })
    cn_topics = [
        "OSI and TCP/IP Reference Architectures",
        "Data Link Framing and Flow Control",
        "CRC Cyclic Redundancy Check",
        "Medium Access Control and CSMA/CD",
        "Network Layer Subnetting"
    ]
    paper_cn = gen_cn.generate_full_paper(config_cn, cn_topics)
    cn_texts = " ".join([q["text"] for q in paper_cn["questions"]]).lower()
    has_cn_terms = ("osi" in cn_texts or "crc" in cn_texts or "data link" in cn_texts or "network" in cn_texts)

    test_b_passed = (no_networks_in_physics and has_physics_terms and has_cn_terms)
    test_results["Test B (Subject-Specific Grounding)"] = "PASSED" if test_b_passed else "FAILED"
    print(f"  Physics mentions physics concepts: {has_physics_terms}")
    print(f"  Physics contains no unexpected CN/DBMS bleed: {no_networks_in_physics}")
    print(f"  Computer Networks mentions network concepts: {has_cn_terms}")
    print(f"  -> Result: {test_results['Test B (Subject-Specific Grounding)']}")

    # -------------------------------------------------------------------------
    # TEST C: Missing topic warning
    # -------------------------------------------------------------------------
    print("\n[TEST C] Testing Missing Topic Detection against Physics Reference...")
    # Ask for a database topic when only Physics is indexed
    missing_topic = "B-Tree Database Indexing and Normalization"
    coverage_check = retriever_physics.check_topic_coverage([
        "Newton Laws of Motion",
        missing_topic
    ])
    print(f"  Supported topics: {[t['topic'] for t in coverage_check['supported_topics']]}")
    print(f"  Missing topics: {coverage_check['missing_topics']}")
    print(f"  Warnings generated: {coverage_check['warnings']}")

    test_c_passed = (missing_topic in coverage_check['missing_topics'] and len(coverage_check['warnings']) > 0)
    test_results["Test C (Missing Topic Detection)"] = "PASSED" if test_c_passed else "FAILED"
    print(f"  -> Result: {test_results['Test C (Missing Topic Detection)']}")

    # -------------------------------------------------------------------------
    # TEST D: Marks validation
    # -------------------------------------------------------------------------
    print("\n[TEST D] Validating Total Marks & Subquestion Marks consistency...")
    sum_marks_physics = sum(q["marks"] for q in paper_physics["questions"])
    is_valid_d, errors_d, _ = PaperValidator.validate_generated_paper(paper_physics)
    print(f"  Configured Max Marks: {config_physics['max_marks']}")
    print(f"  Sum of Questions Marks: {sum_marks_physics}")
    print(f"  Validation Errors: {errors_d}")

    test_d_passed = (sum_marks_physics == 50 and is_valid_d)
    test_results["Test D (Marks Validation)"] = "PASSED" if test_d_passed else "FAILED"
    print(f"  -> Result: {test_results['Test D (Marks Validation)']}")

    # -------------------------------------------------------------------------
    # TEST E: Question-paper formatting & PDF generation
    # -------------------------------------------------------------------------
    print("\n[TEST E] Generating VIT Continuous Assessment Test PDF...")
    output_dir_e = os.path.join(OUTPUT_DIR, "Test_Physics_Paper")
    os.makedirs(output_dir_e, exist_ok=True)
    pdf_path_e = os.path.join(output_dir_e, "Question_Paper_Set_1.pdf")
    tex_path_e = os.path.join(output_dir_e, "Question_Paper_Set_1.tex")

    pdf_renderer_e = VITPaperPDFRenderer(pdf_path_e)
    pdf_renderer_e.render(paper_physics, outcomes=SUBJECT_PRESETS["Physics"]["outcomes"])

    tex_renderer_e = VITLatexRenderer(tex_path_e)
    tex_renderer_e.generate_latex(paper_physics, outcomes=SUBJECT_PRESETS["Physics"]["outcomes"])

    # Verify generated files exist and have substantial size
    pdf_exists = os.path.exists(pdf_path_e) and os.path.getsize(pdf_path_e) > 5000
    tex_exists = os.path.exists(tex_path_e) and os.path.getsize(tex_path_e) > 500

    test_e_passed = (pdf_exists and tex_exists)
    test_results["Test E (VIT Question-Paper Formatting)"] = "PASSED" if test_e_passed else "FAILED"
    print(f"  Generated PDF size: {os.path.getsize(pdf_path_e) if pdf_exists else 0} bytes")
    print(f"  Generated TeX size: {os.path.getsize(tex_path_e) if tex_exists else 0} bytes")
    print(f"  -> Result: {test_results['Test E (VIT Question-Paper Formatting)']}")

    # -------------------------------------------------------------------------
    # TEST F: Problematic & Corrupted PDFs
    # -------------------------------------------------------------------------
    print("\n[TEST F] Testing Problematic (Empty, Corrupted) PDFs...")
    problematic_dir = os.path.join(PROJECT_ROOT, "sample_reference_materials", "Problematic")
    res_f = processor.process_folder(problematic_dir)

    print(f"  Problematic Discovered: {res_f['total_discovered']}")
    print(f"  Problematic Failed Count: {res_f['failed_count']}")
    for s in res_f['statuses']:
        print(f"    - {s.filename}: Status='{s.status}', Error='{s.error_message}'")

    test_f_passed = (res_f['failed_count'] >= 2)
    test_results["Test F (Problematic PDF Handling)"] = "PASSED" if test_f_passed else "FAILED"
    print(f"  -> Result: {test_results['Test F (Problematic PDF Handling)']}")

    # -------------------------------------------------------------------------
    # TEST G: Existing legacy functionality preserved
    # -------------------------------------------------------------------------
    print("\n[TEST G] Verifying Legacy main.py Functions...")
    params = legacy_main.get_random_parameters()
    print(f"  Legacy parameters returned: {params}")
    clean_tex = legacy_main.extract_clean_latex("```latex\n\\documentclass{article}\n\\end{document}\n```")
    print(f"  Legacy extract_clean_latex returned: {clean_tex}")

    # Check existing old question paper files still exist intact
    old_tex_exists = os.path.exists(os.path.join(PROJECT_ROOT, "generated_tex_files", "Question_Paper_Set_1.tex"))
    old_pdf_exists = os.path.exists(os.path.join(PROJECT_ROOT, "pdf_question_papers", "Question_Paper_Set_1.pdf"))
    print(f"  Original generated_tex_files intact: {old_tex_exists}")
    print(f"  Original pdf_question_papers intact: {old_pdf_exists}")

    test_g_passed = (
        isinstance(params, dict) and "building_height" in params and
        clean_tex == "\\documentclass{article}\n\\end{document}" and
        old_tex_exists and old_pdf_exists
    )
    test_results["Test G (Existing Functionality Preserved)"] = "PASSED" if test_g_passed else "FAILED"
    print(f"  -> Result: {test_results['Test G (Existing Functionality Preserved)']}")

    # -------------------------------------------------------------------------
    # TEST H: Final output inspection
    # -------------------------------------------------------------------------
    print("\n[TEST H] Final Complete Paper Export & Inspection...")
    final_dir = os.path.join(OUTPUT_DIR, "Computer_Networks")
    os.makedirs(final_dir, exist_ok=True)
    final_pdf = os.path.join(final_dir, "Question_Paper_Set_1.pdf")
    final_tex = os.path.join(final_dir, "Question_Paper_Set_1.tex")
    final_json = os.path.join(final_dir, "Question_Paper_Set_1.json")
    final_sources = os.path.join(final_dir, "Question_Paper_Set_1_Sources.json")
    final_key = os.path.join(final_dir, "Question_Paper_Set_1_Answer_Key.pdf")

    pdf_rend_h = VITPaperPDFRenderer(final_pdf)
    pdf_rend_h.render(paper_cn, outcomes=SUBJECT_PRESETS["Computer Networks"]["outcomes"])
    pdf_rend_h.render_answer_key(paper_cn, final_key)

    tex_rend_h = VITLatexRenderer(final_tex)
    tex_rend_h.generate_latex(paper_cn, outcomes=SUBJECT_PRESETS["Computer Networks"]["outcomes"])

    with open(final_json, "w", encoding="utf-8") as f:
        json.dump(paper_cn, f, indent=2)

    with open(final_sources, "w", encoding="utf-8") as f:
        json.dump([
            {
                "q_no": q["q_no"],
                "source_pdf": q["source_pdf"],
                "source_pages": q["source_pages"],
                "source_snippet": q["source_snippet"]
            }
            for q in paper_cn["questions"]
        ], f, indent=2)

    all_exist = all(os.path.exists(p) and os.path.getsize(p) > 0 for p in [final_pdf, final_tex, final_json, final_sources, final_key])
    test_h_passed = all_exist
    test_results["Test H (Final Complete Paper Output)"] = "PASSED" if test_h_passed else "FAILED"
    print(f"  Final PDF: {final_pdf} ({os.path.getsize(final_pdf)} bytes)")
    print(f"  Final Answer Key: {final_key} ({os.path.getsize(final_key)} bytes)")
    print(f"  Final TeX: {final_tex} ({os.path.getsize(final_tex)} bytes)")
    print(f"  Final JSON: {final_json} ({os.path.getsize(final_json)} bytes)")
    print(f"  Final Sources: {final_sources} ({os.path.getsize(final_sources)} bytes)")
    print(f"  -> Result: {test_results['Test H (Final Complete Paper Output)']}")

    print("\n" + "=" * 70)
    print("FINAL TEST SUMMARY")
    print("=" * 70)
    all_passed = True
    for test_name, result in test_results.items():
        print(f"  {test_name.ljust(45)}: {result}")
        if result != "PASSED":
            all_passed = False

    print("=" * 70)
    if all_passed:
        print("ALL TESTS PASSED SUCCESSFULLY! (8/8)")
    else:
        print("SOME TESTS FAILED.")
    print("=" * 70)

    return all_passed


if __name__ == "__main__":
    success = run_all_tests()
    sys.exit(0 if success else 1)
