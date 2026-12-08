"""
LaTeX Source Generator for VIT Question Papers
Produces clean, compilable .tex source files and compiles via pdflatex when available.
"""
import os
import re
import shutil
import subprocess
from typing import Dict, Any, List


def escape_latex(text: str) -> str:
    """Escapes common LaTeX control characters while preserving math mode."""
    if not text:
        return ""
    # If the text already has math markers ($...$), handle cautiously
    parts = re.split(r'(\$[^\$]*\$)', text)
    escaped_parts = []
    for part in parts:
        if part.startswith("$") and part.endswith("$"):
            escaped_parts.append(part)
        else:
            p = part
            p = p.replace("\\", "\\textbackslash{}")
            p = p.replace("&", "\\&")
            p = p.replace("%", "\\%")
            p = p.replace("#", "\\#")
            p = p.replace("_", "\\_")
            p = p.replace("{", "\\{")
            p = p.replace("}", "\\}")
            p = p.replace("~", "\\textasciitilde{}")
            p = p.replace("^", "\\textasciicircum{}")
            p = p.replace("\\textbackslash{}", "\\textbackslash")
            escaped_parts.append(p)
    return "".join(escaped_parts)


class VITLatexRenderer:
    """Generates a complete, publication-grade LaTeX .tex document in VIT format."""

    def __init__(self, output_tex_path: str):
        self.output_tex_path = output_tex_path

    def generate_latex(
        self,
        paper_data: Dict[str, Any],
        outcomes: List[Dict[str, str]] = None
    ) -> str:
        """Builds LaTeX document string from paper data."""
        config = paper_data.get("exam_config", {})
        questions = paper_data.get("questions", [])
        if outcomes is None:
            from config import DEFAULT_COURSE_OUTCOMES
            outcomes = DEFAULT_COURSE_OUTCOMES

        school = escape_latex(config.get("school", "SCHOOL OF COMPUTER SCIENCE AND ENGINEERING").upper())
        assessment = escape_latex(config.get("assessment_type", "CONTINUOUS ASSESSMENT TEST - II").upper())
        semester = escape_latex(config.get("semester", "FALL SEMESTER 2026-2027").upper())
        slot = escape_latex(config.get("slot", "D1 + TD1"))
        session = escape_latex(config.get("session", "AN1"))
        prog = escape_latex(config.get("programme_branch", "B.Tech & CSE and all Specializations"))
        course_code = escape_latex(config.get("course_code", "BCSE308L"))
        course_name = escape_latex(config.get("course_name", "Computer Networks"))
        faculty = escape_latex(config.get("faculty_name", "Common to All"))
        class_no = escape_latex(config.get("class_number", "Common to All"))
        exam_date = escape_latex(config.get("exam_date", "10.10.26 (02:00 PM - 03:30 PM)"))
        duration = config.get("duration_minutes", 90)
        max_marks = config.get("max_marks", 50)

        output_dir = os.path.dirname(os.path.abspath(self.output_tex_path))
        os.makedirs(output_dir, exist_ok=True)
        logo_source = os.path.join(os.path.dirname(__file__), "assets", "vit_logo_classic.png")
        logo_target = os.path.join(output_dir, "vit_logo_classic.png")
        if os.path.isfile(logo_source):
            shutil.copy2(logo_source, logo_target)
            logo_header = r"\includegraphics[height=0.72in,keepaspectratio]{vit_logo_classic.png}"
        else:
            logo_header = r"\textbf{\Large VIT}\\\small Vellore Institute of Technology"

        # Build Outcome Items
        outcome_items = []
        for o in outcomes:
            co_code = escape_latex(o.get("co", ""))
            desc = escape_latex(o.get("desc", ""))
            outcome_items.append(f"\\item \\textbf{{{co_code}:}} {desc}")
        outcomes_tex = "\n        ".join(outcome_items)

        # Build Question Rows
        rows = []
        for q in questions:
            q_no = q.get("q_no")
            text = escape_latex(q.get("text", "")).replace("\n", "\\\\")
            marks = q.get("marks")
            co = escape_latex(str(q.get("co", "")).replace("CO", ""))
            bl = escape_latex(str(q.get("bl", "")))
            subq_list = q.get("subquestions", [])

            sub_tex = ""
            if subq_list:
                sub_parts = []
                for sq in subq_list:
                    sub_id = escape_latex(sq.get("sub_id", ""))
                    sq_text = escape_latex(sq.get("text", "")).replace("\n", "\\\\")
                    sq_m = sq.get("marks", "")
                    sub_parts.append(f"\\textbf{{{sub_id})}} {sq_text} \\textit{{({sq_m} marks)}}\\\\")
                sub_tex = "\\vspace{4pt}\n" + "\n".join(sub_parts)

            coding_spec = q.get("coding_spec") or {}
            coding_tex = ""
            if coding_spec:
                spec_parts = [
                    f"\\textbf{{Language:}} {escape_latex(str(coding_spec.get('language', '')))}\\\\",
                    f"\\textbf{{Input:}} {escape_latex(str(coding_spec.get('input_format', '')))}\\\\",
                    f"\\textbf{{Output:}} {escape_latex(str(coding_spec.get('output_format', '')))}\\\\",
                ]
                constraints = coding_spec.get("constraints", [])
                if constraints:
                    spec_parts.append("\\textbf{Constraints:} " + escape_latex("; ".join(map(str, constraints))) + "\\\\")
                for case_no, case in enumerate(coding_spec.get("sample_cases", []), 1):
                    case_input = escape_latex(str(case.get("input", ""))).replace("\n", "\\\\")
                    case_output = escape_latex(str(case.get("output", ""))).replace("\n", "\\\\")
                    spec_parts.append(f"\\textbf{{Sample {case_no} input:}}\\\\{case_input}\\\\")
                    spec_parts.append(f"\\textbf{{Sample {case_no} output:}}\\\\{case_output}\\\\")
                if coding_spec.get("starter_code"):
                    starter = escape_latex(str(coding_spec["starter_code"])).replace("\n", "\\\\")
                    spec_parts.append(f"\\textbf{{Starter code:}}\\\\\\texttt{{{starter}}}\\\\")
                coding_tex = "\\vspace{3pt}\n" + "\n".join(spec_parts)

            q_cell = f"{text}{coding_tex}{sub_tex}"
            row_str = f"{q_no} & {q_cell} & {marks} & {co} & {bl} \\\\ \\hline"
            rows.append(row_str)

        rows_tex = "\n".join(rows)

        tex_content = f"""\\documentclass[10pt,a4paper]{{article}}
\\usepackage[margin=0.5in]{{geometry}}
\\usepackage{{amsmath,amssymb}}
\\usepackage{{array}}
\\usepackage{{longtable}}
\\usepackage{{fancyhdr}}
\\usepackage{{graphicx}}

\\pagestyle{{fancy}}
\\fancyhf{{}}
\\rfoot{{Page \\thepage}}
\\renewcommand{{\\headrulewidth}}{{0pt}}

\\begin{{document}}

% HEADER TABLE
\\noindent
\\begin{{tabular}}{{@{{}}p{{0.68\\textwidth}}r@{{}}}}
{logo_header} & \\framebox[4cm][l]{{\\textbf{{REG.NO.:}}}}\\\\[4pt]
 & \\framebox[4cm][l]{{\\textbf{{SLOT:}} {slot}}}\\\\[4pt]
 & \\framebox[3.2cm][l]{{\\textbf{{Session:}} {session}}}\\\\[8pt]
\\end{{tabular}}

\\begin{{center}}
\\textbf{{\\large {school}}}\\\\
\\textbf{{{assessment}}}\\\\
\\textbf{{{semester}}}
\\end{{center}}

\\vspace{{4pt}}
\\noindent
\\begin{{tabular}}{{@{{}}p{{0.32\\textwidth}} p{{0.66\\textwidth}}@{{}}}}
\\textbf{{Programme Name \\& Branch}} & : {prog} \\\\
\\textbf{{Course Code and Course Name}} & : {course_code} \\& {course_name} \\\\
\\textbf{{Faculty Name(s)}} & : {faculty} \\\\
\\textbf{{Class Number(s)}} & : {class_no} \\\\
\\textbf{{Date of Examination}} & : {exam_date} \\\\
\\textbf{{Exam Duration}} & : {duration} minutes \\hfill \\textbf{{Maximum Marks:}} {max_marks} \\\\
\\end{{tabular}}

\\vspace{{6pt}}
\\noindent\\textbf{{\\underline{{General instruction(s):}}}}
\\begin{{itemize}}
  \\setlength{{\\itemsep}}{{1pt}}
  \\setlength{{\\parskip}}{{0pt}}
  \\item Answer All Questions
  \\item M - Max mark; CO - Course Outcome; BL - Blooms Taxonomy Level (1 - Remember, 2 - Understand, 3 - Apply, 4 - Analyse, 5 - Evaluate, 6 - Create)
  \\item Course Outcomes:
    \\begin{{itemize}}
        {outcomes_tex}
    \\end{{itemize}}
\\end{{itemize}}

\\vspace{{6pt}}
\\setlength{{\\extrarowheight}}{{3pt}}
\\begin{{longtable}}{{|c|p{{9.8cm}}|c|c|c|}}
\\hline
\\textbf{{Q. No}} & \\textbf{{Question}} & \\textbf{{M}} & \\textbf{{CO}} & \\textbf{{BL}} \\\\ \\hline
\\endfirsthead
\\hline
\\textbf{{Q. No}} & \\textbf{{Question}} & \\textbf{{M}} & \\textbf{{CO}} & \\textbf{{BL}} \\\\ \\hline
\\endhead
{rows_tex}
\\end{{longtable}}

\\begin{{center}}
*****************************
\\end{{center}}

\\end{{document}}
"""
        with open(self.output_tex_path, "w", encoding="utf-8") as f:
            f.write(tex_content)

        return self.output_tex_path

    def compile_pdf(self, output_dir: str) -> bool:
        """Attempts to compile the generated .tex to PDF using pdflatex if installed."""
        try:
            result = subprocess.run(
                [
                    "pdflatex",
                    "-interaction=nonstopmode",
                    f"-output-directory={output_dir}",
                f"-jobname={os.path.splitext(os.path.basename(self.output_tex_path))[0]}_LaTeX_preview",
                    self.output_tex_path
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                cwd=output_dir
            )
            return result.returncode == 0
        except FileNotFoundError:
            return False
        except Exception:
            return False
