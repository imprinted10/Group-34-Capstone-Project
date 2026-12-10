"""'Download my data': a PDF with the user's saved notes and a picture of their knowledge graph."""
import io
import math
import time
from xml.sax.saxutils import escape

_REPLACE = {"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-",
            "•": "-", "…": "...", " ": " ", "∈": " in ", "∑": "sum", "≈": "~"}


def clean(text):
    """The built-in PDF fonts only cover Latin-1, so map common symbols and drop the rest."""
    text = str(text or "")
    for k, v in _REPLACE.items():
        text = text.replace(k, v)
    text = "".join(ch if ch == "\n" or ch >= " " else " " for ch in text)
    text = text.encode("latin-1", "replace").decode("latin-1")
    return escape(text).replace("\n", "<br/>")


def _layout(nodes, edges, w, h):
    """Small Fruchterman-Reingold layout (<= 40 nodes, 150 steps): milliseconds of CPU."""
    n = len(nodes)
    idx = {nd["id"]: i for i, nd in enumerate(nodes)}
    pos = [[w / 2 + math.cos(2 * math.pi * i / n) * w * 0.3, h / 2 + math.sin(2 * math.pi * i / n) * h * 0.3]
           for i in range(n)]
    k = math.sqrt(w * h / max(n, 1)) * 0.6
    t = w / 8
    for _ in range(150):
        disp = [[0.0, 0.0] for _ in range(n)]
        for i in range(n):
            for j in range(i + 1, n):
                dx, dy = pos[i][0] - pos[j][0], pos[i][1] - pos[j][1]
                d = math.hypot(dx, dy) or 0.01
                f = k * k / d
                disp[i][0] += dx / d * f; disp[i][1] += dy / d * f
                disp[j][0] -= dx / d * f; disp[j][1] -= dy / d * f
        for e in edges:
            a, b = idx[e["a"]], idx[e["b"]]
            dx, dy = pos[a][0] - pos[b][0], pos[a][1] - pos[b][1]
            d = math.hypot(dx, dy) or 0.01
            f = d * d / k * min(3, 1 + math.log(e["w"]))
            disp[a][0] -= dx / d * f; disp[a][1] -= dy / d * f
            disp[b][0] += dx / d * f; disp[b][1] += dy / d * f
        for i in range(n):  # gentle pull to the centre keeps separate clusters on the page
            disp[i][0] += (w / 2 - pos[i][0]) * 0.08
            disp[i][1] += (h / 2 - pos[i][1]) * 0.08
        for i in range(n):
            d = math.hypot(*disp[i]) or 0.01
            m = min(d, t)
            pos[i][0] = min(w - 50, max(50, pos[i][0] + disp[i][0] / d * m))
            pos[i][1] = min(h - 20, max(20, pos[i][1] + disp[i][1] / d * m))
        t *= 0.97
    # stretch the result to fill the picture (the centre pull otherwise leaves it small)
    xs, ys = [p[0] for p in pos], [p[1] for p in pos]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    return [[60 + (p[0] - x0) / ((x1 - x0) or 1) * (w - 150), 22 + (p[1] - y0) / ((y1 - y0) or 1) * (h - 44)] for p in pos]


def _graph_drawing(gdata, width, colors):
    from reportlab.graphics.shapes import Circle, Drawing, Line, Rect, String
    nodes, edges = gdata["nodes"], gdata["edges"]
    height = width * 0.7
    d = Drawing(width, height)
    d.add(Rect(0, 0, width, height, fillColor=colors["soft"], strokeColor=colors["border"], rx=10, ry=10))
    pos = _layout(nodes, edges, width, height)
    idx = {nd["id"]: i for i, nd in enumerate(nodes)}
    for e in edges:
        a, b = pos[idx[e["a"]]], pos[idx[e["b"]]]
        d.add(Line(a[0], a[1], b[0], b[1], strokeColor=colors["line"], strokeWidth=min(2.5, 0.4 + e["w"] * 0.3)))
    top = max(nd["count"] for nd in nodes)
    for nd, p in zip(nodes, pos):
        r = 3.5 + 5 * math.sqrt(nd["count"] / top)
        d.add(Circle(p[0], p[1], r, fillColor=colors["tint"], strokeColor=colors["accent"], strokeWidth=1))
        d.add(String(p[0] + r + 2, p[1] - 2.5, clean_plain(nd["id"]), fontName="Helvetica", fontSize=6.5, fillColor=colors["ink"]))
    return d


def clean_plain(text):
    return str(text or "").encode("latin-1", "replace").decode("latin-1")


def build_pdf(username, notes, gdata):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer

    ink, muted, accent = colors.HexColor("#2A2518"), colors.HexColor("#6B6249"), colors.HexColor("#A16207")
    pal = {"soft": colors.HexColor("#FEF6D8"), "border": colors.HexColor("#F1E4B0"), "line": colors.HexColor("#B8A878"),
           "tint": colors.HexColor("#FCEFC0"), "accent": accent, "ink": colors.HexColor("#7C4A03")}
    h1 = ParagraphStyle("h1", fontName="Times-Bold", fontSize=22, leading=26, textColor=ink, spaceAfter=4)
    h2 = ParagraphStyle("h2", fontName="Times-Bold", fontSize=15, leading=19, textColor=accent, spaceBefore=14, spaceAfter=6)
    body = ParagraphStyle("body", fontName="Helvetica", fontSize=10, leading=14, textColor=ink, leftIndent=8)
    qstyle = ParagraphStyle("q", fontName="Helvetica-Bold", fontSize=10.5, leading=14, textColor=ink, spaceBefore=6)
    meta = ParagraphStyle("meta", fontName="Helvetica-Oblique", fontSize=8.5, leading=11, textColor=muted)
    small = ParagraphStyle("small", fontName="Helvetica", fontSize=8.5, leading=12, textColor=muted, leftIndent=8)

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm, topMargin=18 * mm,
                            bottomMargin=18 * mm, title="Documents Intelligence System - my data", author=clean_plain(username))
    flow = [Paragraph("Documents Intelligence System", h1),
            Paragraph(f"Workspace: {clean(username)} - saved notes and knowledge graph - generated {time.strftime('%Y-%m-%d %H:%M')}", meta),
            Spacer(1, 4), HRFlowable(width="100%", thickness=0.6, color=accent), Spacer(1, 2),
            Paragraph(f"Saved notes ({len(notes)})", h2)]
    if not notes:
        flow.append(Paragraph("No saved notes.", body))
    for i, n in enumerate(notes, 1):
        if n.get("question"):
            flow.append(Paragraph(f"{i}. Question: {clean(n['question'])}", qstyle))
        else:
            flow.append(Paragraph(f"{i}. My note", qstyle))
        flow.append(Paragraph(clean(n.get("text")), body))
        flow.append(Paragraph(f"{clean(n.get('origin'))} - {clean(n.get('ts'))}", small))
        flow.append(Spacer(1, 6))

    flow.append(Paragraph("Knowledge graph", h2))
    nodes = gdata.get("nodes") or []
    if not nodes:
        flow.append(Paragraph("No documents indexed yet, so there is no graph.", body))
    else:
        s = gdata["stats"]
        flow.append(Paragraph(f"{s['documents']} document(s), {s['passages']} passages, {s['concepts']} concepts, "
                              f"{s['links']} links. The map shows the {len(nodes)} most frequent concepts; larger circles "
                              f"appear in more passages and a line joins concepts that appear together.", small))
        flow.append(Spacer(1, 6))
        flow.append(_graph_drawing(gdata, 170 * mm, pal))
        flow.append(Paragraph("Top concepts", h2))
        flow.append(Paragraph(clean(", ".join(f"{n['id']} ({n['count']})" for n in nodes)), body))
        links = sorted(gdata["edges"], key=lambda e: -e["w"])[:12]
        if links:
            flow.append(Paragraph("Strongest links", h2))
            for e in links:
                flow.append(Paragraph(f"{clean(e['a'])} + {clean(e['b'])} (together in {e['w']} {'passage' if e['w'] == 1 else 'passages'})", body))
    doc.build(flow)
    return buf.getvalue()
