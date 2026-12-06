"""Render docs/final-project-document.md and the demo documents (walkthrough, cheat sheets) to HTML and PDF in build/.

Usage: .venv/bin/python scripts/build_docs.py [markdown files...]
Needs the `markdown` package (uv pip install markdown) and Google Chrome for the PDF step.
"""
import subprocess
import sys
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
OUT = ROOT / "build"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

CSS = """
@page { size: letter; margin: 0.7in 0.75in; }
:root { --ink:#0F172A; --body:#334155; --muted:#64748B; --line:#E2E8F0; --soft:#F1F5F9; --accent:#01A88D; }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { margin:0 auto; max-width: 7.5in; color: var(--body);
       font: 10pt/1.55 -apple-system, "SF Pro Text", "Helvetica Neue", Helvetica, Arial, sans-serif; }
h1 { font-size: 20pt; line-height:1.2; color:#fff; margin:0 0 6px; }
body > h1:first-child { padding: 22px 26px; border-radius: 14px;
       background: linear-gradient(135deg,#0F172A 0%,#134E4A 100%); }
h2 { font-size: 14pt; color: var(--ink); margin: 26px 0 8px; padding-bottom: 4px; border-bottom: 2px solid var(--accent); }
h3 { font-size: 11pt; color: var(--ink); margin: 16px 0 4px; }
h2, h3 { break-after: avoid; }
p { margin: 0 0 8px; }
strong { color: var(--ink); }
a { color: #0E7490; text-decoration: none; }
code { font: 8.6pt "SF Mono", Menlo, monospace; background: var(--soft); padding: 1px 5px; border-radius: 4px; color: var(--ink); }
pre { margin: 8px 0 12px; padding: 10px 12px; border-radius: 8px; background: #0F172A; color: #E2E8F0;
      font: 8.3pt/1.5 "SF Mono", Menlo, monospace; white-space: pre-wrap; word-break: break-word; break-inside: avoid; }
pre code { background: none; color: inherit; padding: 0; font: inherit; }
table { width:100%; border-collapse: separate; border-spacing:0; margin: 6px 0 12px; font-size: 8.8pt;
        border: 1px solid var(--line); border-radius: 10px; overflow: hidden; }
tr { break-inside: avoid; }
th { text-align:left; background: var(--soft); color: var(--ink); font-weight:700; padding: 7px 10px; font-size: 8.3pt; }
td { padding: 6px 10px; border-top: 1px solid var(--line); vertical-align: top; }
td:first-child { font-weight: 600; color: var(--ink); }
img { display:block; max-width:100%; max-height: 8.5in; object-fit: contain; border:1px solid var(--line); border-radius:10px; margin: 10px 0 4px; }
img + p em, p > em:only-child { color: var(--muted); font-size: 8.8pt; }
hr { border: 0; border-top: 1px solid var(--line); margin: 22px 0; }
ul, ol { margin: 0 0 8px; padding-left: 20px; }
li { margin-bottom: 3px; }
blockquote { margin: 8px 0; padding: 8px 14px; border-left: 4px solid var(--accent); background: var(--soft); border-radius: 0 10px 10px 0; }
"""


def render(md_path: Path) -> Path:
    text = md_path.read_text(encoding="utf-8")
    body = markdown.markdown(text, extensions=["tables", "fenced_code", "toc", "sane_lists"])
    title = next((l[2:].strip() for l in text.splitlines() if l.startswith("# ")), md_path.stem)
    html = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{title}</title>'
            f'<base href="{md_path.resolve().parent.as_uri()}/"><style>{CSS}</style></head><body>{body}</body></html>')
    OUT.mkdir(exist_ok=True)
    out = OUT / (md_path.stem + ".html")
    out.write_text(html, encoding="utf-8")
    return out


def to_pdf(html_path: Path) -> Path | None:
    if not Path(CHROME).exists():
        print(f"Chrome not found at {CHROME}; open {html_path} and print to PDF instead")
        return None
    pdf = html_path.with_suffix(".pdf")
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={pdf}", html_path.as_uri()], check=True, capture_output=True)
    return pdf


def main(argv: list[str]) -> None:
    files = [Path(a) for a in argv] or [DOCS / "final-project-document.md", ROOT / "demo" / "demo-walkthrough.md",
                                        ROOT / "demo" / "cheat-sheet.md", ROOT / "demo" / "cheat-sheet-summary.md"]
    for f in files:
        html = render(f)
        pdf = to_pdf(html)
        print(f"{f.name} -> {html.relative_to(ROOT)}" + (f", {pdf.relative_to(ROOT)}" if pdf else ""))


if __name__ == "__main__":
    main(sys.argv[1:])
