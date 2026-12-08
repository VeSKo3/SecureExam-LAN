"""
High-Fidelity VIT Vellore Examination Paper PDF Generator
Faithfully reproduces the layout, typography, headers, rounded boxes,
and bordered question table from the VIT Continuous Assessment Test reference.
"""
import os
import html
from typing import Dict, Any, List
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import inch
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer, KeepTogether, PageBreak
)
from reportlab.pdfgen import canvas
from config import ASSETS_DIR


class NumberedCanvas(canvas.Canvas):
    """Two-pass canvas to dynamically compute and print 'Page X of Y' on bottom right."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self.draw_page_number(num_pages)
            super().showPage()
        super().save()

    def draw_page_number(self, page_count: int):
        self.saveState()
        self.setFont("Helvetica", 9)
        page_str = f"Page {self._pageNumber} of {page_count}"
        # Right aligned at 36 pt from right margin, 24 pt from bottom
        self.drawRightString(A4[0] - 36, 24, page_str)
        self.restoreState()


class VITPaperPDFRenderer:
    """Renders structured exam paper data into a publication-grade VIT Question Paper PDF."""

    def __init__(self, output_path: str):
        self.output_path = output_path
        self.page_width, self.page_height = A4
        self.margin = 36  # 0.5 inch margins
        self.content_width = self.page_width - (2 * self.margin)

        # Style setups
        self.styles = getSampleStyleSheet()
        self._init_custom_styles()

    def _init_custom_styles(self):
        # Base styles
        self.normal = ParagraphStyle(
            'VITNormal',
            parent=self.styles['Normal'],
            fontName='Helvetica',
            fontSize=8.5,
            leading=11.5,
            textColor=colors.black
        )
        self.header_title = ParagraphStyle(
            'VITHeaderTitle',
            fontName='Helvetica-Bold',
            fontSize=10,
            leading=13,
            alignment=1,  # Center
            textColor=colors.black
        )
        self.header_sub = ParagraphStyle(
            'VITHeaderSub',
            fontName='Helvetica-Bold',
            fontSize=9,
            leading=12,
            alignment=1,
            textColor=colors.black
        )
        self.meta_label = ParagraphStyle(
            'VITMetaLabel',
            fontName='Helvetica-Bold',
            fontSize=8.5,
            leading=11,
            textColor=colors.black
        )
        self.meta_val = ParagraphStyle(
            'VITMetaVal',
            fontName='Helvetica',
            fontSize=8.5,
            leading=11,
            textColor=colors.black
        )
        self.inst_bold = ParagraphStyle(
            'VITInstBold',
            fontName='Helvetica-Bold',
            fontSize=8.5,
            leading=11.5,
            textColor=colors.black
        )
        self.inst_text = ParagraphStyle(
            'VITInstText',
            fontName='Helvetica',
            fontSize=8,
            leading=10.5,
            leftIndent=12,
            textColor=colors.black
        )
        self.q_text = ParagraphStyle(
            'VITQuestionText',
            fontName='Helvetica',
            fontSize=8.5,
            leading=11.5,
            textColor=colors.black
        )
        self.sub_q_text = ParagraphStyle(
            'VITSubQuestionText',
            fontName='Helvetica',
            fontSize=8.5,
            leading=11.5,
            leftIndent=10,
            textColor=colors.black
        )
        self.tbl_header = ParagraphStyle(
            'VITTblHeader',
            fontName='Helvetica-Bold',
            fontSize=8.5,
            leading=11,
            alignment=1,
            textColor=colors.black
        )
        self.tbl_center = ParagraphStyle(
            'VITTblCenter',
            fontName='Helvetica',
            fontSize=8.5,
            leading=11,
            alignment=1,
            textColor=colors.black
        )

    def _build_institution_header(self, config: Dict[str, Any]) -> List[Any]:
        """Creates top institutional header: Logo/Title on left, Reg/Slot/Session boxes on right."""
        logo_path = os.path.join(ASSETS_DIR, "vit_logo_classic.png")

        # Left Column: Logo & Titles
        left_flowables = []
        if os.path.exists(logo_path):
            from reportlab.platypus import Image as RLImage
            img = RLImage(logo_path)
            max_width = 2.8 * inch
            max_height = 0.82 * inch
            scale = min(max_width / img.imageWidth, max_height / img.imageHeight)
            img.drawWidth = img.imageWidth * scale
            img.drawHeight = img.imageHeight * scale
            left_flowables.append(img)
        else:
            left_flowables.append(Paragraph("<b>VIT</b><br/><font size=7>Vellore Institute of Technology</font>", self.header_title))

        # Right Column: Registration No, Slot, and Session rounded boxes
        reg_box = Table(
            [[Paragraph("<b>REG.NO.:</b>", self.normal), Paragraph("", self.normal)]],
            colWidths=[55, 95],
            rowHeights=[18]
        )
        reg_box.setStyle(TableStyle([
            ('BOX', (0, 0), (-1, -1), 0.75, colors.black),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 1),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 1),
        ]))

        slot_box = Table(
            [[Paragraph(f"<b>SLOT:</b> {config.get('slot', 'D1 + TD1')}", self.normal)]],
            colWidths=[150],
            rowHeights=[18]
        )
        slot_box.setStyle(TableStyle([
            ('BOX', (0, 0), (-1, -1), 0.75, colors.black),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 1),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 1),
        ]))

        session_box = Table(
            [[Paragraph(f"<b>Session:</b> {config.get('session', 'AN1')}", self.normal)]],
            colWidths=[120],
            rowHeights=[18]
        )
        session_box.setStyle(TableStyle([
            ('BOX', (0, 0), (-1, -1), 0.75, colors.black),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 1),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 1),
        ]))

        right_flowables = [
            reg_box,
            Spacer(1, 4),
            slot_box,
            Spacer(1, 4),
            session_box
        ]

        top_table = Table(
            [[left_flowables, right_flowables]],
            colWidths=[self.content_width - 160, 160]
        )
        top_table.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('ALIGN', (1, 0), (1, 0), 'RIGHT'),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
            ('TOPPADDING', (0, 0), (-1, -1), 0),
        ]))

        # School & Exam Title centered
        school_text = config.get("school", "SCHOOL OF COMPUTER SCIENCE AND ENGINEERING").upper()
        assessment_text = config.get("assessment_type", "CONTINUOUS ASSESSMENT TEST - II").upper()
        semester_text = config.get("semester", "FALL SEMESTER 2026-2027").upper()

        center_banner = [
            Spacer(1, 4),
            Paragraph(school_text, self.header_title),
            Paragraph(assessment_text, self.header_sub),
            Paragraph(semester_text, self.header_sub),
            Spacer(1, 4)
        ]

        return [top_table] + center_banner

    def _build_metadata_section(self, config: Dict[str, Any]) -> Table:
        """Two-column metadata table matching the reference paper."""
        col1_w = 175
        col2_w = self.content_width - col1_w

        data = [
            [
                Paragraph("<b>Programme Name &amp; Branch</b>", self.meta_label),
                Paragraph(f": {config.get('programme_branch', 'B.Tech & CSE and all Specializations')}", self.meta_val)
            ],
            [
                Paragraph("<b>Course Code and Course Name</b>", self.meta_label),
                Paragraph(f": {config.get('course_code', 'BCSE308L')} &amp; {config.get('course_name', 'Computer Networks')}", self.meta_val)
            ],
            [
                Paragraph("<b>Faculty Name(s)</b>", self.meta_label),
                Paragraph(f": {config.get('faculty_name', 'Common to All')}", self.meta_val)
            ],
            [
                Paragraph("<b>Class Number(s)</b>", self.meta_label),
                Paragraph(f": {config.get('class_number', 'Common to All')}", self.meta_val)
            ],
            [
                Paragraph("<b>Date of Examination</b>", self.meta_label),
                Paragraph(f": {config.get('exam_date', '10.10.26 (02:00 PM - 03:30 PM)')}", self.meta_val)
            ],
            [
                Paragraph("<b>Exam Duration</b>", self.meta_label),
                Table(
                    [[
                        Paragraph(f": {config.get('duration_minutes', 90)} minutes", self.meta_val),
                        Paragraph(f"<b>Maximum Marks:</b> {config.get('max_marks', 50)}", self.meta_label)
                    ]],
                    colWidths=[180, col2_w - 180]
                )
            ]
        ]

        meta_table = Table(data, colWidths=[col1_w, col2_w])
        meta_table.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 1),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 1),
            ('LEFTPADDING', (0, 0), (-1, -1), 0),
            ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ]))
        return meta_table

    def _build_instructions_section(self, config: Dict[str, Any], outcomes: List[Dict[str, str]]) -> List[Any]:
        """General instruction(s) and Course Outcomes bullet points."""
        flowables = [
            Spacer(1, 3),
            Paragraph("<u>General instruction(s):</u>", self.inst_bold),
            Spacer(1, 2),
            Paragraph("&bull; Answer All Questions", self.inst_text),
            Paragraph("&bull; M - Max mark; CO - Course Outcome; BL - Blooms Taxonomy Level (1 - Remember, 2 - Understand, 3 - Apply, 4 - Analyse, 5 - Evaluate, 6 - Create)", self.inst_text),
            Paragraph("&bull; Course Outcomes:", self.inst_text),
        ]

        # Add course outcomes with proper indentation
        for outcome in outcomes:
            co_code = outcome.get("co", "")
            desc = outcome.get("desc", "")
            co_style = ParagraphStyle(
                'CODesc',
                parent=self.inst_text,
                leftIndent=24
            )
            flowables.append(Paragraph(f"<b>{co_code}:</b> {desc}", co_style))

        flowables.append(Spacer(1, 4))
        return flowables

    def _build_question_table(self, questions: List[Dict[str, Any]]) -> Table:
        """
        Builds the main bordered question table with columns:
        Q. No | Question | M | CO | BL
        """
        # Column widths totaling exactly content_width (523.27 pt)
        w_qno = 34
        w_m = 28
        w_co = 30
        w_bl = 38
        w_question = self.content_width - (w_qno + w_m + w_co + w_bl)

        col_widths = [w_qno, w_question, w_m, w_co, w_bl]

        # Table Header
        header_row = [
            Paragraph("<b>Q.<br/>No</b>", self.tbl_header),
            Paragraph("<b>Question</b>", self.tbl_header),
            Paragraph("<b>M</b>", self.tbl_header),
            Paragraph("<b>CO</b>", self.tbl_header),
            Paragraph("<b>BL</b>", self.tbl_header)
        ]

        table_data = [header_row]

        for q in questions:
            q_no = str(q.get("q_no", ""))
            main_text = html.escape(str(q.get("text", ""))).replace("\n", "<br/>")
            marks = str(q.get("marks", ""))
            co = str(q.get("co", ""))
            bl = str(q.get("bl", ""))
            subquestions = q.get("subquestions", [])

            # Build Question cell flowables
            q_flowables = [Paragraph(main_text, self.q_text)]

            coding_spec = q.get("coding_spec") or {}
            if coding_spec:
                spec_lines = [
                    f"<b>Language:</b> {html.escape(str(coding_spec.get('language', '')))}",
                    f"<b>Input:</b> {html.escape(str(coding_spec.get('input_format', '')))}",
                    f"<b>Output:</b> {html.escape(str(coding_spec.get('output_format', '')))}",
                ]
                constraints = coding_spec.get("constraints", [])
                if constraints:
                    spec_lines.append("<b>Constraints:</b> " + html.escape("; ".join(map(str, constraints))))
                for case_no, case in enumerate(coding_spec.get("sample_cases", []), 1):
                    case_input = html.escape(str(case.get("input", ""))).replace("\n", "<br/>")
                    case_output = html.escape(str(case.get("output", ""))).replace("\n", "<br/>")
                    spec_lines.append(f"<b>Sample {case_no} input:</b><br/>{case_input}")
                    spec_lines.append(f"<b>Sample {case_no} output:</b><br/>{case_output}")
                if coding_spec.get("starter_code"):
                    starter = html.escape(str(coding_spec["starter_code"])).replace("\n", "<br/>")
                    spec_lines.append(f"<b>Starter code:</b><br/><font name='Courier'>{starter}</font>")
                q_flowables.append(Spacer(1, 3))
                q_flowables.append(Paragraph("<br/>".join(spec_lines), self.sub_q_text))

            if subquestions:
                for sq in subquestions:
                    sub_id = sq.get("sub_id", "")
                    sq_text = html.escape(str(sq.get("text", ""))).replace("\n", "<br/>")
                    sq_marks = sq.get("marks", "")
                    sq_line = f"<b>{html.escape(str(sub_id))})</b> {sq_text} <i>({html.escape(str(sq_marks))} marks)</i>"
                    q_flowables.append(Spacer(1, 2))
                    q_flowables.append(Paragraph(sq_line, self.sub_q_text))

            row = [
                Paragraph(f"<b>{q_no}</b>", self.tbl_center),
                q_flowables,
                Paragraph(marks, self.tbl_center),
                Paragraph(co.replace("CO", ""), self.tbl_center),  # VIT table shows '2', '3' or 'CO2'
                Paragraph(bl, self.tbl_center)
            ]
            table_data.append(row)

        table = Table(table_data, colWidths=col_widths, repeatRows=1)
        table.setStyle(TableStyle([
            ('GRID', (0, 0), (-1, -1), 0.6, colors.black),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('ALIGN', (0, 0), (0, -1), 'CENTER'),
            ('ALIGN', (2, 0), (-1, -1), 'CENTER'),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('LEFTPADDING', (0, 0), (-1, -1), 4),
            ('RIGHTPADDING', (0, 0), (-1, -1), 4),
        ]))
        return table

    def render(
        self,
        paper_data: Dict[str, Any],
        outcomes: List[Dict[str, str]] = None
    ) -> str:
        """Renders paper data into the target PDF file."""
        config = paper_data.get("exam_config", {})
        questions = paper_data.get("questions", [])
        if outcomes is None:
            from config import DEFAULT_COURSE_OUTCOMES
            outcomes = DEFAULT_COURSE_OUTCOMES

        doc = SimpleDocTemplate(
            self.output_path,
            pagesize=A4,
            leftMargin=self.margin,
            rightMargin=self.margin,
            topMargin=self.margin,
            bottomMargin=self.margin
        )

        story = []

        # 1. Institutional Header
        story.extend(self._build_institution_header(config))

        # 2. Metadata Section
        story.append(self._build_metadata_section(config))

        # 3. Instructions & Course Outcomes
        story.extend(self._build_instructions_section(config, outcomes))

        # 4. Question Table
        story.append(self._build_question_table(questions))

        # 5. End marker
        story.append(Spacer(1, 10))
        story.append(Paragraph("*****************************", ParagraphStyle(
            'VITEndMarker',
            fontName='Helvetica',
            fontSize=10,
            alignment=1,
            textColor=colors.black
        )))

        # Build PDF with two-pass NumberedCanvas for 'Page X of Y'
        doc.build(story, canvasmaker=NumberedCanvas)
        return self.output_path

    def render_answer_key(
        self,
        paper_data: Dict[str, Any],
        output_path: str
    ) -> str:
        """Renders an organized Answer Key and marking guide PDF for the teacher."""
        config = paper_data.get("exam_config", {})
        questions = paper_data.get("questions", [])

        doc = SimpleDocTemplate(
            output_path,
            pagesize=A4,
            leftMargin=self.margin,
            rightMargin=self.margin,
            topMargin=self.margin,
            bottomMargin=self.margin
        )

        story = []
        story.append(Paragraph(f"<b>ANSWER KEY &amp; MARKING GUIDE</b>", self.header_title))
        story.append(Paragraph(f"<b>{config.get('course_code', '')} - {config.get('course_name', '')}</b>", self.header_sub))
        story.append(Paragraph(f"Assessment: {config.get('assessment_type', '')} | Max Marks: {config.get('max_marks', 50)}", self.normal))
        story.append(Spacer(1, 10))

        for q in questions:
            q_no = q.get("q_no")
            marks = q.get("marks")
            co = q.get("co")
            bl = q.get("bl")
            source = q.get("source_pdf", "N/A")
            pages = q.get("source_pages", [])
            answer = q.get("answer", "No solution provided.")

            story.append(Paragraph(f"<b>Question {q_no}</b> <i>({marks} Marks, {co}, {bl})</i>", self.meta_label))
            story.append(Paragraph(f"<b>Source:</b> {source} (Pages: {', '.join(map(str, pages))})", ParagraphStyle('Src', parent=self.normal, textColor=colors.navy)))
            story.append(Spacer(1, 3))
            safe_answer = html.escape(str(answer)).replace("\n", "<br/>")
            story.append(Paragraph(f"<b>Solution / Marking Rubric:</b><br/>{safe_answer}", self.normal))
            story.append(Spacer(1, 10))

        doc.build(story, canvasmaker=NumberedCanvas)
        return output_path
