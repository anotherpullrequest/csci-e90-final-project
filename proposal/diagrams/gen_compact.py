"""Compact one-page architecture diagram (Tier 1 solid, Tier 2 dashed). Usage: python3 gen_compact.py <out_dir>"""
import sys
from pathlib import Path

OUT = Path(sys.argv[1]); OUT.mkdir(parents=True, exist_ok=True)
FONT = "'Helvetica Neue', Helvetica, Arial, sans-serif"
INK, MUTED, LINE, BG = "#0F172A", "#64748B", "#94A3B8", "#F8FAFC"
C = {"client": "#475569", "security": "#DD344C", "ai": "#01A88D", "compute": "#ED7100",
     "database": "#C925D1", "storage": "#7AA116", "mgmt": "#E7157B", "network": "#8C4FFF", "external": "#334155"}
W, H, CW, CH = 1100, 330, 185, 72
X = [20, 240, 460, 680, 900]
Y = [24, 134, 244]
parts, arrows = [], []


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def card(col, row, title, sub, color, abbr, t2=False):
    x, y = X[col], Y[row]
    dash = ' stroke-dasharray="5 4" stroke-width="1.6"' if t2 else ""
    stroke = color if t2 else "#E2E8F0"
    parts.append(f'<rect x="{x}" y="{y+3}" width="{CW}" height="{CH}" rx="12" fill="#0F172A" fill-opacity="0.05"/>')
    parts.append(f'<rect x="{x}" y="{y}" width="{CW}" height="{CH}" rx="12" fill="#fff" stroke="{stroke}"{dash}/>')
    parts.append(f'<rect x="{x}" y="{y+14}" width="4" height="{CH-28}" rx="2" fill="{color}"/>')
    cy = y + CH / 2
    parts.append(f'<rect x="{x+14}" y="{cy-18}" width="36" height="36" rx="9" fill="{color}"/>')
    parts.append(f'<text x="{x+32}" y="{cy+4.5}" font-size="{12 if len(abbr) <= 3 else 10}" font-weight="700" '
                 f'fill="#fff" text-anchor="middle">{esc(abbr)}</text>')
    lines = sub if isinstance(sub, list) else [sub]
    ty = cy - 3 - 8 * (len(lines) - 1)
    parts.append(f'<text x="{x+60}" y="{ty}" font-size="15" font-weight="700" fill="{INK}">{esc(title)}</text>')
    for i, s in enumerate(lines):
        parts.append(f'<text x="{x+60}" y="{ty+18+i*15}" font-size="12.5" fill="{MUTED}">{esc(s)}</text>')
    if t2:
        parts.append(f'<rect x="{x+CW-40}" y="{y-9}" width="34" height="18" rx="9" fill="{color}"/>')
        parts.append(f'<text x="{x+CW-23}" y="{y+4}" font-size="11" font-weight="700" fill="#fff" text-anchor="middle">T2</text>')


def arrow(d, color=LINE, dashed=False, label=None, lx=0, ly=0, anchor="middle", both=False):
    dash = ' stroke-dasharray="6 5"' if dashed else ""
    start = ' marker-start="url(#h)"' if both else ""
    arrows.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="2"{dash} marker-end="url(#h)"{start}/>')
    if label:
        arrows.append(f'<text x="{lx}" y="{ly}" font-size="12" font-weight="600" fill="{MUTED}" text-anchor="{anchor}" '
                      f'paint-order="stroke" stroke="{BG}" stroke-width="5">{esc(label)}</text>')


# Agent core band behind columns B-C
parts.append(f'<rect x="{X[1]-10}" y="10" width="{X[2]+CW-X[1]+20}" height="{Y[1]+CH-0}" rx="16" fill="{C["ai"]}" '
             f'fill-opacity="0.06" stroke="{C["ai"]}" stroke-opacity="0.5" stroke-dasharray="6 5"/>')
parts.append(f'<text x="{X[1]+76}" y="{Y[1]+CH+28}" font-size="12" font-weight="700" fill="{C["ai"]}" '
             f'text-anchor="start" letter-spacing="0.6">AMAZON BEDROCK AGENTCORE</text>')

card(0, 0, "Claude Code", ["customer / staff", "persona (T1 client)"], C["client"], "CC")
card(0, 1, "Cognito", ["sign-in · JWT", "role claim"], C["security"], "COG")
card(0, 2, "Storefront", ["CloudFront + S3", "API on Fargate"], C["network"], "WEB", t2=True)
card(1, 0, "Runtime", ["Strands support", "agent + Memory"], C["ai"], "RT")
card(1, 2, "Bedrock", "Claude model", C["ai"], "LLM")
card(2, 0, "Gateway", ["MCP · JWT auth", "Cedar policies"], C["ai"], "GW")
card(2, 1, "Interceptor", ["Bedrock Guardrails", "PII + injection"], C["security"], "INT")
card(2, 2, "CloudWatch", "decision events", C["mgmt"], "CW")
card(3, 0, "Store tools", ["Lambda: catalog,", "reviews, returns"], C["compute"], "λ")
card(3, 1, "Knowledge", ["Base · S3 support", "& return docs"], C["storage"], "KB")
card(3, 2, "Dashboard", ["Fargate + ALB", "allow/deny/mask"], C["compute"], "UI")
card(4, 0, "DynamoDB", ["cards · prices", "orders · reviews"], C["database"], "DDB")
card(4, 1, "Price refresh", ["EventBridge + λ", "raw vs graded"], C["external"], "$", t2=True)

# Legend
lx, ly = X[4], Y[2] + 14
parts.append(f'<rect x="{lx}" y="{ly}" width="{CW}" height="22" rx="7" fill="#fff" stroke="#E2E8F0"/>')
parts.append(f'<text x="{lx+12}" y="{ly+15.5}" font-size="12" fill="{INK}"><tspan font-weight="700">Solid</tspan> Tier 1 MVP</text>')
parts.append(f'<rect x="{lx}" y="{ly+30}" width="{CW}" height="22" rx="7" fill="#fff" stroke="{MUTED}" stroke-dasharray="5 4"/>')
parts.append(f'<text x="{lx+12}" y="{ly+45.5}" font-size="12" fill="{INK}"><tspan font-weight="700">Dashed</tspan> Tier 2 add-ons</text>')

m = Y[0] + CH / 2
arrow(f"M{X[0]+CW},{m-10} L{X[1]-2},{m-10}", label="JWT", lx=(X[0]+CW+X[1])/2, ly=m-16)
arrow(f"M{X[0]+92},{Y[0]+CH} L{X[0]+92},{Y[1]-2}", dashed=True, color=C["security"])
arrow(f"M{X[0]+CW},{Y[2]+36} L{X[0]+CW+16},{Y[2]+36} L{X[0]+CW+16},{m+14} L{X[1]-2},{m+14}",
      dashed=True, color=C["network"], label="chat", lx=X[0]+CW+20, ly=Y[1]+40, anchor="start")
arrow(f"M{X[1]+60},{Y[0]+CH} L{X[1]+60},{Y[2]-2}", both=True, label="reason", lx=X[1]+68, ly=Y[1]+20, anchor="start")
arrow(f"M{X[1]+CW},{m} L{X[2]-2},{m}", label="MCP", lx=(X[1]+CW+X[2])/2, ly=m-7)
arrow(f"M{X[2]+CW},{m} L{X[3]-2},{m}", label="permit", lx=(X[2]+CW+X[3])/2, ly=m-7)
arrow(f"M{X[3]+CW},{m} L{X[4]-2},{m}", color=C["database"])
arrow(f"M{X[3]+92},{Y[0]+CH} L{X[3]+92},{Y[1]-2}", color=C["storage"])
arrow(f"M{X[3]+30},{Y[0]+CH} L{X[2]+CW+2},{Y[1]+20}", color=C["compute"], label="result", lx=X[3]-8, ly=Y[1]-10, anchor="end")
arrow(f"M{X[2]},{Y[1]+20} L{X[1]+CW+2},{Y[0]+CH-6}", dashed=True, label="screened", lx=X[1]+CW-8, ly=Y[1]+16, anchor="end")
arrow(f"M{X[2]+92},{Y[1]+CH} L{X[2]+92},{Y[2]-2}", color=C["mgmt"])
arrow(f"M{X[2]+CW},{Y[2]+36} L{X[3]-2},{Y[2]+36}", color=C["mgmt"])
arrow(f"M{X[4]+92},{Y[1]} L{X[4]+92},{Y[0]+CH+2}", dashed=True, color=C["database"])

defs = (f'<defs><marker id="h" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
        f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{LINE}"/></marker></defs>')
svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="{FONT}">'
       f'{defs}<rect width="{W}" height="{H}" fill="{BG}"/>' + "".join(parts) + "".join(arrows) + "</svg>")
(OUT / "compact-architecture.svg").write_text(svg)
print("ok")
