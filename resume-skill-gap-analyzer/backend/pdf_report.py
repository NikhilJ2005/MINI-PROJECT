"""A candidate's resume check as a PDF."""

import io
from datetime import datetime
from html import escape
from typing import Dict, List

import pymupdf

_STYLE = """
body { font-family: sans-serif; font-size: 10pt; color: #0f172a; line-height: 1.4; }
h1 { font-size: 20pt; margin: 0 0 2pt; }
h2 { font-size: 13pt; color: #1d4ed8; margin: 16pt 0 4pt; }
h3 { font-size: 10.5pt; margin: 9pt 0 2pt; }
p { margin: 0 0 5pt; }
li { margin-bottom: 3pt; }
.grey { color: #64748b; }
.quote { color: #475569; margin-left: 14pt; font-size: 9pt; }
.good { color: #15803d; } .some { color: #a16207; } .bad { color: #b91c1c; }
"""


def _skills(title: str, skills: List[Dict]) -> str:
    if not skills:
        return ""
    rows = [f"<h3>{title}</h3>"]
    for s in skills:
        possible = s.get("possible") if not s["found"] else None
        if possible:
            kind, label = "some", "Possible match, worded differently"
        elif not s["found"]:
            kind, label = "bad", "Not found"
        elif s["from_work"]:
            kind, label = "good", "Used in a job or project"
        else:
            kind, label = "some", "Only mentioned"
        through = f" (through {escape(s['via'])})" if s.get("via") else ""
        rows.append(f'<p><b>{escape(s["skill"])}</b>: <span class="{kind}">{label}{through}</span></p>')
        line = possible["line"] if possible else s["line"]
        if line:
            rows.append(f'<p class="quote">&ldquo;{escape(line)}&rdquo;</p>')
    return "".join(rows)


def _list(items) -> str:
    return "<ul>" + "".join(f"<li>{escape(str(i))}</li>" for i in items) + "</ul>"


def report_html(report: Dict) -> str:
    match, name = report["match"], (report.get("candidate_info") or {}).get("name", "")
    html = [
        f"<h1>Your resume shows {match['must_met']} of {match['must_total']} must-haves</h1>",
        f'<p class="grey">{escape(" · ".join(filter(None, [name, report["target_role"]])))}</p>',
    ]
    html += [f'<p class="grey">{escape(w)}</p>' for w in report.get("warnings") or []]
    if report.get("fixes"):
        html.append("<h2>Fix these first</h2><ol>" + "".join(
            f"<li><b>{escape(f['title'])}</b><br/>{escape(f['detail'])}</li>" for f in report["fixes"]) + "</ol>")
    html += ["<h2>Your skills</h2>", _skills("Must-have", match["must_have"]),
             _skills("Nice-to-have", match["nice_to_have"])]

    feedback = report.get("ai_feedback") or {}
    if feedback:
        html += ["<h2>Improve it</h2>", f"<p>{escape(feedback.get('overall_advice') or '')}</p>",
                 _list(feedback.get("resume_tips") or [])]
        if feedback.get("bullet_suggestions"):
            html += ["<h3>Stronger versions of your lines</h3>",
                     '<p class="grey">Written by AI from your own lines. Leave out anything that isn\'t true for you.</p>',
                     _list(feedback["bullet_suggestions"])]
        if feedback.get("keyword_suggestions"):
            html += ["<h3>Words this role looks for</h3>",
                     '<p class="grey">Add them only if you have used them.</p>',
                     f"<p>{escape(', '.join(map(str, feedback['keyword_suggestions'])))}</p>"]
    if report.get("ai_interview_questions"):
        html += ["<h2>Practise</h2>", _list(q.get("question", "") for q in report["ai_interview_questions"])]
    plan = report.get("ai_learning_path") or report.get("learning_path") or []
    if plan:
        html.append("<h2>Learn</h2>")
        for item in plan:
            detail = item.get("project_idea") or item.get("suggested_path") or ""
            html.append(f"<p><b>{escape(str(item.get('skill', '')))}</b>: {escape(str(detail))}</p>")
    return "".join(html)


def build_pdf(report: Dict) -> bytes:
    buffer = io.BytesIO()
    writer = pymupdf.DocumentWriter(buffer)
    page = pymupdf.paper_rect("a4")
    story, more = pymupdf.Story(report_html(report), user_css=_STYLE), 1
    while more:
        device = writer.begin_page(page)
        more, _ = story.place(page + (50, 50, -50, -60))
        story.draw(device)
        writer.end_page()
    writer.close()

    document = pymupdf.open("pdf", buffer.getvalue())
    made = datetime.fromisoformat(report["generated_at"]).strftime("%d %B %Y").lstrip("0")
    for number, sheet in enumerate(document, 1):
        sheet.insert_text((50, page.height - 32), f"SkillSync resume check, {made}", fontsize=8, color=(.4, .45, .55))
        sheet.insert_text((page.width - 90, page.height - 32), f"{number} of {len(document)}", fontsize=8, color=(.4, .45, .55))
    document.set_metadata({"title": f"Resume check: {report['target_role']}", "author": "SkillSync"})
    return document.tobytes(garbage=3, deflate=True)
