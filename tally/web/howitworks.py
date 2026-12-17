"""The architecture diagram (inline SVG, no script) and the list of test modules for the technical page."""
from __future__ import annotations

import ast
from html import escape
from pathlib import Path

TESTS = Path(__file__).resolve().parents[2] / "tests"

BOXES = {
    "el": [
        ("Πηγές", ["ERP: παραστατικά, γραμμές,", "συναλλασσόμενοι, συμψηφισμοί", "myDATA: έσοδα, έξοδα, MARK", "Τράπεζες: αντίγραφα κίνησης"], False),
        ("Ανάγνωση", ["Αντίγραφο ERP μόνο για", "ανάγνωση (SQL ή web service)", "myDATA REST API", "camt.053 / MT940 / API"], False),
        ("Συμφωνία", ["Βιβλία ↔ myDATA (MARK,", "ΑΦΜ + αριθμός, ποσά)", "Βιβλία ↔ τράπεζα (ποσό,", "ημ/νία, IBAN, αιτιολογία)"], True),
        ("Έλεγχοι", ["ΦΠΑ μήνα: βιβλία/myDATA", "Μετρητά ≥ 500 €, ΑΦΜ, VIES", "Δελτία χωρίς τιμολόγιο", "Ενηλικίωση, ληξιπρόθεσμα"], True),
        ("Αποθήκευση", ["SQLite στο demo", "PostgreSQL στην παραγωγή", "Κάθε εύρημα με την πηγή", "του (παραστατικό, MARK, γραμμή)"], False),
        ("Έξοδοι", ["Σελίδες web, e-mail", "Excel / CSV, REST API", "Βοηθός (MCP) για ερωτήσεις", "σε φυσική γλώσσα"], False),
    ],
    "en": [
        ("Sources", ["ERP: documents, lines,", "traders, settlements", "myDATA: income, expenses, MARK", "Banks: statements"], False),
        ("Read", ["Read-only ERP copy", "(SQL or web service)", "myDATA REST API", "camt.053 / MT940 / API"], False),
        ("Reconcile", ["Books ↔ myDATA (MARK,", "tax number + number, amounts)", "Books ↔ bank (amount, date,", "IBAN, reference)"], True),
        ("Check", ["Monthly VAT: books/myDATA", "Cash ≥ €500, tax numbers, VIES", "Delivery notes not invoiced", "Ageing, overdue"], True),
        ("Store", ["SQLite in the demo", "PostgreSQL in production", "Every finding with its source", "(document, MARK, line)"], False),
        ("Outputs", ["Web pages, e-mail", "Excel / CSV, REST API", "Assistant (MCP) for questions", "in plain language"], False),
    ],
}
ARROWS = {"el": ["SQL · XML · camt", "γραμμές", "αντιστοιχίσεις", "ευρήματα", "JSON · HTML"],
          "en": ["SQL · XML · camt", "rows", "matches", "findings", "JSON · HTML"]}


def arch_svg(lang: str = "el") -> str:
    boxes, arrows = BOXES[lang], ARROWS[lang]
    w, h, gap, x0, y0 = 182, 132, 34, 8, 30
    parts = [f'<svg class="arch" viewBox="0 0 {x0 * 2 + len(boxes) * w + (len(boxes) - 1) * gap} {y0 + h + 16}" role="img" aria-label="architecture">']
    for i, (title, lines, core) in enumerate(boxes):
        x = x0 + i * (w + gap)
        parts.append(f'<g class="{"is-core" if core else ""}"><rect class="arch-rect" x="{x}" y="{y0}" width="{w}" height="{h}" rx="3"/>'
                     f'<rect class="arch-band" x="{x}" y="{y0}" width="{w}" height="26" rx="3"/>'
                     f'<text class="arch-title" x="{x + 10}" y="{y0 + 18}">{escape(title)}</text>')
        for j, ln in enumerate(lines):
            parts.append(f'<text class="arch-text" x="{x + 10}" y="{y0 + 48 + j * 20}">{escape(ln)}</text>')
        parts.append("</g>")
        if i < len(boxes) - 1:
            ax = x + w
            ay = y0 + h / 2
            parts.append(f'<line class="arch-line" x1="{ax + 2}" y1="{ay}" x2="{ax + gap - 6}" y2="{ay}"/>'
                         f'<path class="arch-head" d="M{ax + gap - 6},{ay - 4} L{ax + gap},{ay} L{ax + gap - 6},{ay + 4}Z"/>'
                         f'<text class="arch-label" x="{ax + gap / 2}" y="{y0 - 8}" text-anchor="middle">{escape(arrows[i])}</text>')
    parts.append("</svg>")
    return "".join(parts)


def test_modules() -> list[dict]:
    out = []
    for f in sorted(TESTS.glob("test_*.py")):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        doc = ast.get_docstring(tree) or ""
        n = sum(1 for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"))
        out.append(dict(name=f.name, doc=doc.split("\n")[0], n=n))
    return out
