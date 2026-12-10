"""Markdown to a Word document, for downloading a knowledge document (e.g. a Positioning
Report) to send on.

Covers what agents write: headings, paragraphs, bold, italic, inline code, links, bullet and
numbered lists (nested by indent), tables, code blocks and rules. Anything else is kept as
plain text, so nothing is lost.
"""

import io
import re

from docx import Document
from docx.enum.text import WD_BREAK
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

_INLINE = re.compile(r"(\*\*(.+?)\*\*|__(.+?)__|\[([^\]]+)\]\((https?://[^)\s]+)\)"
                     r"|`([^`]+)`|\*(?!\s)(.+?)\*|(?<![\w])_(?!\s)(.+?)_(?![\w]))")
_TABLE_RULE = re.compile(r"^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?$")
_BULLET = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_NUMBER = re.compile(r"^(\s*)\d+[.)]\s+(.*)$")
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*$")
_BR = re.compile(r"<br\s*/?>", re.I)


def _link(paragraph, url: str, text: str) -> None:
    rel = paragraph.part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), rel)
    run = OxmlElement("w:r")
    props = OxmlElement("w:rPr")
    color = OxmlElement("w:color")
    color.set(qn("w:val"), "1F5FAD")
    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "single")
    props.append(color)
    props.append(underline)
    run.append(props)
    t = OxmlElement("w:t")
    t.text = text
    t.set(qn("xml:space"), "preserve")
    run.append(t)
    link.append(run)
    paragraph._p.append(link)


def _text(paragraph, text: str, bold: bool = False) -> None:
    """Add Markdown inline text to a paragraph, with bold, italic, code, links and <br>."""
    lines = _BR.split(text)
    for n, line in enumerate(lines):
        if n:
            paragraph.add_run().add_break(WD_BREAK.LINE)
        pos = 0
        for m in _INLINE.finditer(line):
            if m.start() > pos:
                paragraph.add_run(line[pos:m.start()]).bold = bold or None
            strong, strong2, label, url, code, em, em2 = m.groups()[1:]
            if strong or strong2:
                paragraph.add_run(strong or strong2).bold = True
            elif url:
                _link(paragraph, url, label)
            elif code:
                r = paragraph.add_run(code)
                r.font.name = "Consolas"
                r.bold = bold or None
            else:
                r = paragraph.add_run(em or em2)
                r.italic = True
                r.bold = bold or None
            pos = m.end()
        if pos < len(line):
            paragraph.add_run(line[pos:]).bold = bold or None


def _cells(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line)]


def _table(doc, rows: list[str]) -> None:
    header = _cells(rows[0])
    body = [_cells(r) for r in rows[1:] if not _TABLE_RULE.match(r.strip())]
    cols = max([len(header), *(len(r) for r in body)])
    table = doc.add_table(rows=1 + len(body), cols=cols)
    table.style = "Table Grid"
    for i, row in enumerate([header, *body]):
        for j in range(cols):
            cell = table.rows[i].cells[j]
            _text(cell.paragraphs[0], row[j] if j < len(row) else "", bold=i == 0)
    doc.add_paragraph()


def _list_style(doc, kind: str, level: int) -> str:
    name = f"List {kind}" + (f" {level + 1}" if level else "")
    return name if name in [s.name for s in doc.styles] else f"List {kind}"


def to_docx(markdown: str, title: str = "") -> bytes:
    doc = Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(11)
    if title:
        doc.core_properties.title = title
    lines = markdown.replace("\r\n", "\n").split("\n")
    i, para = 0, []

    def flush():
        if para:
            _text(doc.add_paragraph(), " ".join(s.strip() for s in para))
            para.clear()

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if stripped.startswith("```"):
            flush()
            i += 1
            code = []
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            p = doc.add_paragraph()
            r = p.add_run("\n".join(code))
            r.font.name = "Consolas"
            r.font.size = Pt(9.5)
        elif not stripped:
            flush()
        elif m := _HEADING.match(stripped):
            flush()
            depth = len(m.group(1))  # "#" is the title, "##" heading 1, "###" heading 2...
            _text(doc.add_heading(level=0 if depth == 1 else min(depth - 1, 4)), m.group(2))
        elif re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", stripped):
            flush()
        elif stripped.startswith("|") and i + 1 < len(lines) \
                and _TABLE_RULE.match(lines[i + 1].strip()):
            flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(lines[i])
                i += 1
            _table(doc, rows)
            continue
        elif m := (_BULLET.match(line) or _NUMBER.match(line)):
            flush()
            level = min(len(m.group(1).replace("\t", "  ")) // 2, 2)
            kind = "Bullet" if m.re is _BULLET else "Number"
            _text(doc.add_paragraph(style=_list_style(doc, kind, level)), m.group(2))
        elif stripped.startswith(">"):
            flush()
            p = doc.add_paragraph()
            _text(p, stripped.lstrip("> "))
            for r in p.runs:
                r.italic = True
                r.font.color.rgb = RGBColor(0x55, 0x55, 0x55)
        else:
            para.append(line)
        i += 1
    flush()
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def filename(title: str) -> str:
    """A safe .docx file name from a document title."""
    name = re.sub(r"[^\w\s·.,()&+-]", "", title).replace("·", "-")
    return (re.sub(r"\s+", " ", name).strip() or "document")[:120] + ".docx"
