"""
SecureExam-LAN — Computer Networks Examination Generator
Preserves original legacy question-generation pipeline while providing
the enhanced retrieval-grounded VIT examination generation system.
"""
import os
import sys
import random
import re
import subprocess
import argparse
import ollama

# ------------------------------------------------------------------
# 1. PRESERVED LEGACY CONFIGURATION & DIRECTORIES
# ------------------------------------------------------------------
MODEL_NAME = "qwen3:8b"  # Your local Ollama model tag
TEX_OUTPUT_DIR = "generated_tex_files"
PDF_OUTPUT_DIR = "pdf_question_papers"

# ------------------------------------------------------------------
# 2. PRESERVED RANDOM PARAMETERS (Original Physics Projectile)
# ------------------------------------------------------------------
def get_random_parameters():
    return {
        "building_height": round(random.uniform(10.0, 30.0), 2),
        "initial_velocity": random.randint(5, 25),
        "mass_kg": round(random.uniform(0.5, 5.0), 2),
        "time_seconds": round(random.uniform(2.0, 8.0), 1),
    }

# ------------------------------------------------------------------
# 3. PRESERVED PROMPT TEMPLATE (Original Physics Projectile)
# ------------------------------------------------------------------
PROMPT_TEMPLATE = r"""
You are a university professor creating an exam question paper.
Generate a complete, valid LaTeX document.

Subject: {subject}
Paper Set Variation: #{paper_num}

CRITICAL INSTRUCTIONS:
- Return ONLY pure LaTeX code starting with \documentclass{{article}} and ending with \end{{document}}.
- Do NOT wrap the response in markdown backticks (e.g., do not use ```latex).
- Use standard packages like amsmath, geometry, and hyperref.

NUMERICAL PARAMETERS TO USE EXACTLY:
- Height of Building (h): {building_height} meters
- Initial Velocity (v0): {initial_velocity} m/s
- Object Mass (m): {mass_kg} kg
- Time Elapsed (t): {time_seconds} seconds

Paper Requirements:
1. Section A: 3 Conceptual Short Questions.
2. Section B: 2 Numerical Problems (Projectile motion using height/velocity; Work/Energy using mass/time).
3. Section C: Brief Answer Key showing step-by-step calculations with LaTeX math syntax ($...$ or \begin{{equation}} ... \end{{equation}}).
"""

# ------------------------------------------------------------------
# 4. PRESERVED HELPER TO CLEAN LATEX RESPONSE
# ------------------------------------------------------------------
def extract_clean_latex(text: str) -> str:
    """Strips Markdown backticks if the model accidentally includes them."""
    text = re.sub(r"^```latex\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"^```\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"```$", "", text, flags=re.MULTILINE)
    return text.strip()

# ------------------------------------------------------------------
# 5. PRESERVED GENERATE AND COMPILE PIPELINE (Original Functionality)
# ------------------------------------------------------------------
def generate_and_compile(subject: str = "Physics - Mechanics", total_papers: int = 70):
    """
    Original function generating randomized physics LaTeX documents via Ollama
    and compiling to PDF using pdflatex. Fully preserved.
    """
    os.makedirs(TEX_OUTPUT_DIR, exist_ok=True)
    os.makedirs(PDF_OUTPUT_DIR, exist_ok=True)

    print(f"🚀 Generating and compiling {total_papers} LaTeX paper(s)...\n")

    for i in range(1, total_papers + 1):
        params = get_random_parameters()
        prompt = PROMPT_TEMPLATE.format(subject=subject, paper_num=i, **params)

        print(f"[{i}/{total_papers}] Generating LaTeX via Ollama...", end="", flush=True)

        try:
            response = ollama.chat(
                model=MODEL_NAME,
                messages=[{"role": "user", "content": prompt}],
                options={"temperature": 0.3}
            )

            latex_content = extract_clean_latex(response['message']['content'])
            tex_filename = f"Question_Paper_Set_{i}.tex"
            tex_path = os.path.join(TEX_OUTPUT_DIR, tex_filename)

            with open(tex_path, "w", encoding="utf-8") as f:
                f.write(latex_content)

            print(" Saved! Compiling PDF...", end="", flush=True)

            # Compile LaTeX directly to PDF with automatic package downloading enabled
            result = subprocess.run(
                [
                    "pdflatex",
                    "-interaction=nonstopmode",
                    "-enable-installer",
                    f"-output-directory={PDF_OUTPUT_DIR}",
                    tex_path
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True
            )

            if result.returncode == 0:
                print(" Done!")
            else:
                print(f"\n❌ Compilation failed for set {i}. Check logs in {PDF_OUTPUT_DIR}")

        except FileNotFoundError:
            print("\n❌ Error: 'pdflatex' executable not found. Please ensure MiKTeX/TeXLive is installed.")
            break
        except Exception as e:
            print(f"\n❌ Unexpected error on paper {i}: {e}")


# ------------------------------------------------------------------
# 6. ENHANCED CLI & APPLICATION ENTRY POINT
# ------------------------------------------------------------------
def run_cli_generation(reference_folder: str, subject: str = "Computer Networks", max_marks: int = 50, num_q: int = 5):
    """Headless CLI generation using the enhanced retrieval and VIT renderer pipeline."""
    from pdf_processor import PDFProcessor
    from retriever import BM25Retriever
    from generator import QuestionGenerator
    from renderer_pdf import VITPaperPDFRenderer
    from renderer_latex import VITLatexRenderer
    from config import DEFAULT_EXAM_CONFIG, OUTPUT_DIR
    import json

    print(f"📖 Processing reference folder: {reference_folder}")
    proc = PDFProcessor()
    res = proc.process_folder(reference_folder)
    print(f"✅ Discovered: {res['total_discovered']} | Processed: {res['success_count']} | Chunks: {len(res['chunks'])}")

    retriever = BM25Retriever(res["chunks"])
    gen = QuestionGenerator(retriever)

    cfg = dict(DEFAULT_EXAM_CONFIG)
    cfg["course_name"] = subject
    cfg["max_marks"] = max_marks
    cfg["num_questions"] = num_q

    print(f"⚙️ Generating {num_q} questions for '{subject}' (Max Marks: {max_marks})...")
    paper_data = gen.generate_full_paper(
        cfg,
        syllabus_topics=[f"Topic {i}" for i in range(1, num_q + 1)],
        progress_callback=lambda cur, tot, msg: print(f"[{cur}/{tot}] {msg}")
    )

    subj_dir = os.path.join(OUTPUT_DIR, subject.replace(" ", "_"))
    os.makedirs(subj_dir, exist_ok=True)

    pdf_out = os.path.join(subj_dir, "Question_Paper_Set_1.pdf")
    tex_out = os.path.join(subj_dir, "Question_Paper_Set_1.tex")
    json_out = os.path.join(subj_dir, "Question_Paper_Set_1.json")

    print(f"📄 Rendering VIT Examination Paper PDF: {pdf_out}")
    renderer = VITPaperPDFRenderer(pdf_out)
    renderer.render(paper_data)

    print(f"📝 Generating LaTeX source: {tex_out}")
    tex_renderer = VITLatexRenderer(tex_out)
    tex_renderer.generate_latex(paper_data)

    with open(json_out, "w", encoding="utf-8") as f:
        json.dump(paper_data, f, indent=2)

    print(f"🎉 Question paper generation complete! Files saved in: {subj_dir}")


def main():
    parser = argparse.ArgumentParser(description="SecureExam-LAN: VIT Question Paper Generator")
    parser.add_argument("--legacy", action="store_true", help="Run original physics generator from main.py")
    parser.add_argument("--cli", action="store_true", help="Run headless CLI generation without GUI")
    parser.add_argument("--folder", type=str, default="", help="Path to reference materials folder for CLI mode")
    parser.add_argument("--subject", type=str, default="Computer Networks", help="Subject name for CLI mode")
    parser.add_argument("--marks", type=int, default=50, help="Maximum marks (default: 50)")
    parser.add_argument("--questions", type=int, default=5, help="Number of questions (default: 5)")
    parser.add_argument("--papers", type=int, default=1, help="Total papers to generate for legacy mode")

    args = parser.parse_args()

    # Legacy generator retained above for possible later use, but disabled
    # from the active application entry point.
    if args.cli:
        if not args.folder or not os.path.exists(args.folder):
            print("❌ Error: Please specify a valid --folder path when running with --cli.")
            sys.exit(1)
        run_cli_generation(args.folder, subject=args.subject, max_marks=args.marks, num_q=args.questions)
    else:
        # Default: Launch Enhanced Teacher GUI
        from gui import launch_gui
        launch_gui()


if __name__ == "__main__":
    main()
