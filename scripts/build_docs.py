"""Render docs/final-project-document_Al_Pacheco.md and the demo documents (walkthrough, cheat sheets) to PDF next to each
markdown file (docs/, demo/); the intermediate HTML goes to build/.

Usage: .venv/bin/python scripts/build_docs.py [markdown files...]
Needs the `markdown` package (uv pip install markdown) and Google Chrome for the PDF step.
"""
import re
import subprocess
import sys
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
OUT = ROOT / "build"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

CSS = """
@page { size: letter; margin: 0.6in 0.65in; }
:root { --ink:#0F172A; --body:#334155; --muted:#64748B; --line:#E2E8F0; --soft:#F1F5F9;
        --accent:#01A88D; --accent-2:#0E7490; --deny:#DD344C; }
* { box-sizing: border-box; }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { margin:0 auto; max-width: 7.6in; color: var(--body);
       font: 10pt/1.55 -apple-system, "SF Pro Text", "Helvetica Neue", Helvetica, Arial, sans-serif; }
/* hero */
.hero { border-radius: 14px; padding: 22px 26px 20px; color: #fff;
        background: linear-gradient(135deg, #0F172A 0%, #134E4A 100%); }
.eyebrow { font-size: 8.5pt; letter-spacing: .14em; text-transform: uppercase; color: #5EEAD4; font-weight: 700; }
.hero h1 { margin: 6px 0 4px; font-size: 20pt; line-height: 1.2; letter-spacing: -.01em; color: #fff; }
.tagline { margin: 0; color: #CBD5E1; font-size: 10.5pt; }
.meta { display: flex; flex-wrap: wrap; gap: 8px 22px; margin-top: 16px; padding-top: 14px;
        border-top: 1px solid rgba(255,255,255,.15); font-size: 9pt; }
.meta div span { display: block; font-size: 7.5pt; letter-spacing: .1em; text-transform: uppercase; color: #94A3B8; }
.meta div b { color: #fff; font-weight: 600; }
.coauthor { margin-left: auto; align-self: center; padding: 5px 11px; border-radius: 999px;
            background: rgba(94,234,212,.14); border: 1px solid rgba(94,234,212,.4); color: #99F6E4; font-size: 8.5pt; }
h1 { font-size: 20pt; line-height: 1.2; color: var(--ink); margin: 0 0 10px; }
.lead { font-size: 10.5pt; margin: 16px 0 10px; }
/* sections */
h2 { display: flex; align-items: center; gap: 10px; margin: 24px 0 8px; font-size: 13.5pt; color: var(--ink); letter-spacing: -.01em; }
h2 .n { display: inline-grid; place-items: center; min-width: 24px; height: 24px; padding: 0 6px; border-radius: 7px;
        background: var(--accent); color: #fff; font-size: 10pt; }
h3 { margin: 16px 0 4px; font-size: 10.5pt; color: var(--ink); }
h2, h3 { break-after: avoid; }
p { margin: 0 0 8px; }
strong { color: var(--ink); }
a { color: var(--accent-2); text-decoration: none; }
code { font: 8.6pt "SF Mono", Menlo, monospace; background: var(--soft); padding: 1px 5px; border-radius: 4px; color: var(--ink); }
pre { margin: 8px 0 12px; padding: 10px 12px; border-radius: 8px; background: #0F172A; color: #E2E8F0;
      font: 7.6pt/1.5 "SF Mono", Menlo, monospace; white-space: pre-wrap; word-break: break-word; break-inside: avoid; }
pre code { background: none; color: inherit; padding: 0; font: inherit; }
table { width:100%; border-collapse: separate; border-spacing:0; margin: 6px 0 12px; font-size: 8.8pt;
        border: 1px solid #99F6E4; border-radius: 10px; overflow: hidden; }
tr { break-inside: avoid; }
th { text-align:left; background: #134E4A; color: #fff; font-weight:700; padding: 7px 10px; font-size: 8.3pt; letter-spacing: .03em; }
td { padding: 6px 10px; border-top: 1px solid #CCFBF1; vertical-align: top; }
tbody tr:nth-child(even) td { background: #F0FDFA; }
td:first-child { font-weight: 600; color: #134E4A; }
td code { background: #E0F2FE; color: #0C4A6E; }
td:first-child code { background: #CCFBF1; color: #115E59; }
.pill { display: inline-block; padding: 1px 8px; margin-right: 4px; border-radius: 999px; font-size: 7.6pt; font-weight: 700;
        letter-spacing: .04em; text-transform: uppercase; white-space: nowrap; vertical-align: 1px; }
.pill.allow { background: #DCFCE7; color: #166534; }
.pill.deny { background: #FEE2E2; color: #991B1B; }
.pill.confirm { background: #FEF3C7; color: #92400E; }
.pill.info { background: #E0E7FF; color: #3730A3; }
figure { margin: 0; break-inside: avoid; }
img { display:block; max-width:100%; max-height: 9.1in; object-fit: contain; border:1px solid var(--line); border-radius:10px; margin: 10px auto 4px; }
.fig { margin: 0 0 12px; font-size: 8.5pt; color: var(--muted); }
.figref { display: inline-block; padding: 1px 8px; border-radius: 999px; background: #CCFBF1; color: #115E59; font-size: 8pt; font-weight: 700; }
.note { margin: 10px 0 14px; padding: 12px 14px; border-radius: 10px; background: var(--soft); border: 1px solid var(--line);
        font-size: 8.8pt; color: var(--muted); break-inside: avoid; }
.note b, .note strong { color: var(--ink); }
.links { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin: 8px 0 12px; }
.links div { border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; break-inside: avoid; }
.links .wide { grid-column: 1 / -1; }
.links .tag { display: inline-block; font-size: 7.5pt; font-weight: 700; letter-spacing: .08em; text-transform: uppercase;
              padding: 2px 8px; border-radius: 999px; margin-bottom: 4px; background: #CCFBF1; color: #115E59; }
.links ul, .links p { margin: 0; font-size: 9.3pt; }
.links ul { padding-left: 18px; }
hr { border: 0; border-top: 1px solid var(--line); margin: 22px 0; }
ul, ol { margin: 0 0 8px; padding-left: 20px; }
li { margin-bottom: 3px; }
blockquote { margin: 8px 0; padding: 8px 14px; border-left: 4px solid var(--accent); background: var(--soft); border-radius: 0 10px 10px 0; }
"""

# Hero header text per document (the proposal PDF's look). Others get a plain title.
HERO = {
    "final-project-document_Al_Pacheco": {
        "eyebrow": "CSCI E-90 · Cloud Services and Infrastructure · Final Project",
        "tagline": "PokeManager — a Pokémon card collection manager with a policy-enforced AI assistant on Amazon Bedrock AgentCore",
        "meta": [("Author", "Al Pacheco"), ("School", "Harvard Extension School, Fall 2026"), ("Date", "December 7, 2026"),
                 ("Platform", "AWS")],
    },
}


def style(body: str, stem: str) -> str:
    """Give the rendered markdown the proposal's look: hero, numbered sections, figure pills, note and link boxes."""
    m = re.match(r'\s*<h1[^>]*>(.*?)</h1>\s*', body, flags=re.DOTALL)
    if m and stem in HERO:
        h = HERO[stem]
        meta = "".join(f"<div><span>{k}</span><b>{v}</b></div>" for k, v in h["meta"])
        hero = (f'<header class="hero"><div class="eyebrow">{h["eyebrow"]}</div><h1>{m.group(1)}</h1>'
                f'<p class="tagline">{h["tagline"]}</p><div class="meta">{meta}'
                f'<div class="coauthor">✦ Co-authored with Claude Code</div></div></header>')
        rest = body[m.end():]
        # the bold course line under the title repeats the hero; drop it, and make the description the lead paragraph
        rest = re.sub(r'^\s*<p><strong>CSCI E-90[^<]*</strong></p>\s*', "", rest)
        rest = re.sub(r'^(\s*)<p>', r'\1<p class="lead">', rest, count=1)
        body = hero + rest
        # Videos + Source code + Built with -> two link boxes and a note
        body = re.sub(r'<p><strong>Videos</strong></p>\s*<ul>(.*?)</ul>\s*<p><strong>Source code:</strong>(.*?)</p>'
                      r'\s*<p><strong>Live site:</strong>(.*?)</p>',
                      r'<div class="links"><div><span class="tag">Videos</span><ul>\1</ul></div>'
                      r'<div><span class="tag">Source code</span><p>\2</p></div>'
                      r'<div class="wide"><span class="tag">Live site</span><p>\3</p></div></div>', body, count=1, flags=re.DOTALL)
        body = re.sub(r'<p><strong>Built with:</strong>(.*?)</p>', r'<div class="note"><b>Built with.</b>\1</div>', body, count=1, flags=re.DOTALL)
    body = re.sub(r'<h2[^>]*>(\d+)\.\s*(.*?)</h2>', r'<h2><span class="n">\1</span>\2</h2>', body)
    # verdict words at the start of a table cell become colored pills, as in the proposal's scene table
    kinds = {"forbid": "deny", "refused": "deny", "denied": "deny", "permit": "allow", "approved": "allow", "allowed": "allow",
             "listed": "allow", "bought": "allow", "deny": "deny", "allow": "allow", "confirm": "confirm", "confirmed": "confirm"}
    def pill(m: re.Match) -> str:
        word = m.group(1)
        return f'<td><span class="pill {kinds[word.lower()]}">{word}</span>'
    body = re.sub(r'<td>(' + "|".join(kinds) + r')\b(?=[ ,.;:]|</td>)', pill, body, flags=re.IGNORECASE)
    # keep each image on the same page as its caption
    body = re.sub(r'<p>(<img[^>]*>)</p>\s*(<p class="fig">.*?</p>)', r'<figure>\1\2</figure>', body, flags=re.DOTALL)
    return body


def captions(text: str) -> str:
    """Turn `*Figure N. caption*` lines into styled paragraphs before the main conversion (the italics are fragile)."""
    def one(m: re.Match) -> str:
        inner = markdown.markdown(m.group(2), extensions=["sane_lists"]).removeprefix("<p>").removesuffix("</p>")
        return f'<p class="fig"><span class="figref">Figure {m.group(1)}</span>&nbsp; {inner}</p>'
    return re.sub(r'^\*Figure (\d+)\.\s*(.*)\*$', one, text, flags=re.MULTILINE)


def render(md_path: Path) -> Path:
    text = md_path.read_text(encoding="utf-8")
    body = style(markdown.markdown(captions(text), extensions=["tables", "fenced_code", "toc", "sane_lists"]), md_path.stem)
    title = next((l[2:].strip() for l in text.splitlines() if l.startswith("# ")), md_path.stem)
    html = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{title}</title>'
            f'<base href="{md_path.resolve().parent.as_uri()}/"><style>{CSS}</style></head><body>{body}</body></html>')
    OUT.mkdir(exist_ok=True)
    out = OUT / (md_path.stem + ".html")
    out.write_text(html, encoding="utf-8")
    return out


def to_pdf(html_path: Path, pdf: Path) -> Path | None:
    if not Path(CHROME).exists():
        print(f"Chrome not found at {CHROME}; open {html_path} and print to PDF instead")
        return None
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={pdf}", html_path.as_uri()], check=True, capture_output=True)
    return pdf


def main(argv: list[str]) -> None:
    files = [Path(a) for a in argv] or [DOCS / "final-project-document_Al_Pacheco.md", ROOT / "demo" / "demo-walkthrough.md",
                                        ROOT / "demo" / "cheat-sheet.md", ROOT / "demo" / "cheat-sheet-summary.md"]
    for f in files:
        html = render(f)
        pdf = to_pdf(html, f.with_suffix(".pdf"))
        print(f"{f.name} -> {html.relative_to(ROOT)}" + (f", {pdf.relative_to(ROOT)}" if pdf else ""))


if __name__ == "__main__":
    main(sys.argv[1:])
