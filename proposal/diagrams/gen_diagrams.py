"""Generate modern-style architecture SVGs for the CSCI E-90 proposal."""
import sys
from pathlib import Path

OUT = Path(sys.argv[1])
OUT.mkdir(parents=True, exist_ok=True)

FONT = "'Helvetica Neue', Helvetica, Arial, sans-serif"
INK, MUTED, LINE, BG = "#0F172A", "#64748B", "#94A3B8", "#F8FAFC"
# AWS architecture-icon category colors
C = {
    "client": "#475569", "security": "#DD344C", "ai": "#01A88D", "compute": "#ED7100",
    "database": "#C925D1", "storage": "#7AA116", "mgmt": "#E7157B", "network": "#8C4FFF",
    "integration": "#E7157B", "external": "#334155",
}


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class D:
    def __init__(self, w, h, title, subtitle):
        self.w, self.h, self.parts = w, h, []
        self.parts.append(f'<rect width="{w}" height="{h}" fill="{BG}"/>')
        self.parts.append(f'<text x="40" y="58" font-size="28" font-weight="700" fill="{INK}">{esc(title)}</text>')
        self.parts.append(f'<text x="40" y="88" font-size="16" fill="{MUTED}">{esc(subtitle)}</text>')
        self.arrows = []

    def group(self, x, y, w, h, label, color, note=None):
        self.parts.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="20" fill="{color}" fill-opacity="0.05" '
            f'stroke="{color}" stroke-opacity="0.55" stroke-width="1.5" stroke-dasharray="6 5"/>')
        tw = len(label) * 9.4 + 26
        self.parts.append(f'<rect x="{x+16}" y="{y-13}" width="{tw}" height="26" rx="13" fill="{color}"/>')
        self.parts.append(f'<text x="{x+28}" y="{y+5}" font-size="13" font-weight="700" fill="#fff" '
                          f'letter-spacing="0.3">{esc(label)}</text>')
        if note:
            self.parts.append(f'<text x="{x+w/2}" y="{y+h-14}" font-size="12.5" fill="{MUTED}" '
                              f'text-anchor="middle" font-style="italic">{esc(note)}</text>')

    def card(self, x, y, w, title, sub, color, abbr, h=72, faded=False):
        op = ' opacity="0.55"' if faded else ""
        self.parts.append(f'<g{op}>')
        self.parts.append(f'<rect x="{x}" y="{y+3}" width="{w}" height="{h}" rx="14" fill="#0F172A" fill-opacity="0.06"/>')
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="#fff" stroke="#E2E8F0"/>')
        self.parts.append(f'<rect x="{x}" y="{y+14}" width="4" height="{h-28}" rx="2" fill="{color}"/>')
        cy = y + h / 2
        self.parts.append(f'<rect x="{x+16}" y="{cy-20}" width="40" height="40" rx="10" fill="{color}"/>')
        fs = 13 if len(abbr) <= 3 else 11
        self.parts.append(f'<text x="{x+36}" y="{cy+4.5}" font-size="{fs}" font-weight="700" fill="#fff" '
                          f'text-anchor="middle">{esc(abbr)}</text>')
        lines = sub if isinstance(sub, list) else [sub]
        ty = cy - 4 - 8 * (len(lines) - 1)
        self.parts.append(f'<text x="{x+68}" y="{ty}" font-size="15" font-weight="700" fill="{INK}">{esc(title)}</text>')
        for i, s in enumerate(lines):
            self.parts.append(f'<text x="{x+68}" y="{ty+19+i*16}" font-size="12.5" fill="{MUTED}">{esc(s)}</text>')
        self.parts.append('</g>')

    def chip(self, x, y, w, text, color, h=44):
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="#fff" stroke="{color}" stroke-opacity="0.45"/>')
        self.parts.append(f'<circle cx="{x+18}" cy="{y+h/2}" r="5" fill="{color}"/>')
        self.parts.append(f'<text x="{x+32}" y="{y+h/2+5}" font-size="13.5" font-family="Menlo, monospace" fill="{INK}">{esc(text)}</text>')

    def arrow(self, d, color=LINE, dashed=False, label=None, lx=None, ly=None, step=None, sx=None, sy=None,
              anchor="middle", both=False):
        dash = ' stroke-dasharray="6 5"' if dashed else ""
        start = ' marker-start="url(#hs)"' if both else ""
        self.arrows.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="2"{dash} '
                           f'marker-end="url(#h)"{start}/>')
        if label:
            self.arrows.append(f'<text x="{lx}" y="{ly}" font-size="12.5" fill="{MUTED}" text-anchor="{anchor}" '
                               f'font-weight="600" paint-order="stroke" stroke="{BG}" stroke-width="5">{esc(label)}</text>')
        if step is not None:
            self.badge(sx, sy, step)

    def badge(self, x, y, n):
        self.arrows.append(f'<circle cx="{x}" cy="{y}" r="12" fill="{INK}" stroke="#fff" stroke-width="2.5"/>')
        self.arrows.append(f'<text x="{x}" y="{y+4.5}" font-size="12.5" font-weight="700" fill="#fff" text-anchor="middle">{n}</text>')

    def legend(self, x, y, items, cols=2, colw=560):
        for i, (n, text) in enumerate(items):
            cx, cy = x + (i % cols) * colw, y + (i // cols) * 28
            self.badge(cx, cy, n)
            self.arrows.append(f'<text x="{cx+22}" y="{cy+5}" font-size="14" fill="{INK}">{esc(text)}</text>')

    def text(self, x, y, s, size=13, color=MUTED, anchor="start", weight="400"):
        self.parts.append(f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" text-anchor="{anchor}" '
                          f'font-weight="{weight}">{esc(s)}</text>')

    def save(self, name):
        defs = (f'<defs><marker id="h" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{LINE}"/></marker>'
                f'<marker id="hs" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{LINE}"/></marker></defs>')
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
               f'viewBox="0 0 {self.w} {self.h}" font-family="{FONT}">{defs}'
               + "".join(self.parts) + "".join(self.arrows) + "</svg>")
        (OUT / name).write_text(svg)


# ---------------------------------------------------------------- Phase 1
d = D(1600, 1010, "Phase 1 · Tier 1 MVP — Governed AI support agent",
      "Every tool call is authenticated, authorized by Cedar, screened by Guardrails, and logged to the governance dashboard")

# Groups
d.group(40, 130, 240, 400, "CLIENT & IDENTITY", C["client"])
d.group(320, 130, 320, 520, "AMAZON BEDROCK AGENTCORE", C["ai"])
d.group(1000, 130, 260, 520, "STORE TOOLS · LAMBDA", C["compute"], note="gateway targets · fake customer data")
d.group(1300, 130, 260, 400, "DATA", C["database"])
d.group(320, 700, 600, 120, "GOVERNANCE", C["mgmt"])

# Client
d.card(60, 170, 200, "Claude Code", ["customer / staff", "persona"], C["client"], "CC")
d.card(60, 420, 200, "Cognito", ["user pool + groups", "role claim (pre-token)"], C["security"], "COG")

# AgentCore
d.card(340, 170, 280, "Runtime", ["Strands support agent", "+ Memory (per user)"], C["ai"], "RT")
d.card(340, 290, 280, "Gateway", ["MCP endpoint", "JWT inbound auth"], C["ai"], "GW")
d.card(340, 410, 280, "Policy engine", ["Cedar: refund limit, return", "window, graded cards, roles"], C["security"], "POL")
d.card(340, 550, 280, "Response interceptor", ["Lambda · screens every", "tool result"], C["compute"], "INT")

# Bedrock column
d.card(700, 170, 240, "Bedrock · Claude", "agent reasoning model", C["ai"], "LLM")
d.card(700, 550, 240, "Bedrock Guardrails", ["PII masking ·", "prompt-attack filter"], C["security"], "GR")

# Tools
tools = ["support_search", "catalog / price_check", "get_reviews", "lookup_order", "process_return"]
for i, t in enumerate(tools):
    d.chip(1020, 175 + i * 66, 220, t, C["compute"])

# Data
d.card(1320, 170, 220, "Knowledge Base", ["S3 support docs", "card care · returns"], C["storage"], "KB")
d.card(1320, 360, 220, "DynamoDB", ["sets · cards · prices", "orders · reviews"], C["database"], "DDB")

# Observability
d.card(340, 728, 260, "CloudWatch Logs", "metadata-only decision events", C["mgmt"], "CW", h=72)
d.card(640, 728, 260, "Governance dashboard", ["FastAPI · ECS Fargate", "ALB + Cognito login"], C["compute"], "UI")
d.card(1320, 728, 220, "Seed script", ["TCGdex sets + cards", "fake orders"], C["external"], "SEED")

# Arrows
d.arrow("M160,242 L160,418", step=1, sx=160, sy=330, label="sign in", lx=176, ly=334, anchor="start")
d.arrow("M260,206 L338,206", step=2, sx=299, sy=206, label="JWT", lx=299, ly=190)
d.arrow("M620,206 L698,206", both=True, step=3, sx=659, sy=206, label="reason", lx=659, ly=190)
d.arrow("M480,242 L480,288", step=4, sx=480, sy=265, label="MCP tool call", lx=498, ly=270, anchor="start")
d.arrow("M480,362 L480,408", step=5, sx=480, sy=385, label="authorize", lx=498, ly=390, anchor="start")
d.arrow("M620,326 L1018,326", step=6, sx=820, sy=326, label="permitted call → tool", lx=820, ly=310)
d.arrow("M1240,197 L1318,197", color=C["storage"])
d.arrow("M1240,330 L1318,396", color=C["database"])
d.arrow("M1018,500 L975,500 L975,638 L590,638 L590,624", color=C["compute"], label="tool result", lx=983, ly=490, anchor="start")
d.arrow("M698,586 L622,586", step=7, sx=660, sy=586, label="screen", lx=660, ly=570, both=True)
d.arrow("M340,586 L300,586 L300,228 L338,228", dashed=True, label="clean / masked result", lx=310, ly=275,
        anchor="start")
d.arrow("M480,622 L480,726", step=8, sx=480, sy=672, label="decision event", lx=498, ly=677, anchor="start")
d.arrow("M600,764 L638,764")
d.arrow("M1430,726 L1430,434", color=C["database"], label="seed", lx=1442, ly=600, anchor="start")

d.legend(60, 870, [
    (1, "User signs in; token carries a role claim"), (5, "Gateway asks Cedar: is this user allowed this call?"),
    (2, "Claude Code sends the request to the support agent"), (6, "Permitted calls reach the store tool Lambda"),
    (3, "Agent reasons with Claude on Bedrock"), (7, "Interceptor masks PII / quarantines injection via Guardrails"),
    (4, "Agent calls store tools over MCP via the Gateway"), (8, "Decision logged; dashboard shows allow/deny/mask/quarantine"),
], cols=2, colw=620)
d.save("phase1-architecture.svg")

# ---------------------------------------------------------------- Phase 2
d = D(1600, 1180, "Phase 2 · Tier 2 — Storefront, chat widget and live pricing",
      "The storefront chat reuses the Phase 1 governed agent unchanged; a daily job keeps raw vs graded prices fresh")

d.group(40, 130, 240, 160, "SHOPPER", C["client"])
d.group(320, 130, 280, 520, "EDGE & IDENTITY", C["network"])
d.group(640, 130, 280, 520, "APPLICATION", C["compute"])
d.group(960, 130, 300, 520, "FROM PHASE 1 · REUSED AS-IS", C["ai"])
d.group(1300, 130, 260, 520, "DATA", C["database"])
d.group(320, 760, 1240, 240, "PRICING PIPELINE", C["integration"])

d.card(60, 170, 200, "Browser", ["browse · cart ·", "chat widget"], C["client"], "WEB")

d.card(340, 170, 240, "CloudFront", "CDN · HTTPS", C["network"], "CF")
d.card(340, 290, 240, "S3", "storefront web app", C["storage"], "S3")
d.card(340, 410, 240, "Application LB", "routes /api to Fargate", C["network"], "ALB")
d.card(340, 530, 240, "Cognito", ["shopper sign-in", "(same user pool)"], C["security"], "COG")

d.card(660, 410, 240, "Store API", ["FastAPI · ECS Fargate", "catalog · cart · orders"], C["compute"], "API")
d.card(660, 530, 240, "Mock checkout", "no real payments", C["compute"], "PAY", faded=True)

d.card(980, 170, 260, "AgentCore Runtime", "support agent + Memory", C["ai"], "RT")
d.card(980, 290, 260, "Gateway + Cedar", ["+ Guardrails", "response interceptor"], C["ai"], "GW")
d.card(980, 410, 260, "Store tool Lambdas", "catalog · reviews · returns", C["compute"], "λ")
d.card(980, 530, 260, "Governance dashboard", "same live decision feed", C["mgmt"], "UI")

d.card(1320, 290, 220, "DynamoDB", ["full catalog ·", "price history"], C["database"], "DDB")

d.card(340, 820, 240, "EventBridge Scheduler", "daily cron", C["integration"], "EB")
d.card(660, 820, 240, "Price refresh Lambda", ["fetch raw + graded", "prices per card"], C["compute"], "λ")
d.card(980, 820, 260, "Card pricing API", ["raw market vs graded", "(PSA / CGC) resale"], C["external"], "API")
d.card(660, 916, 240, "Secrets Manager", "pricing API key", C["security"], "SM", h=60)
d.card(1320, 820, 220, "TCGdex", ["sets + cards", "one-time catalog seed"], C["external"], "TCG")

# Arrows
d.arrow("M260,190 L338,190", step=1, sx=299, sy=190, label="load site", lx=299, ly=174)
d.arrow("M460,242 L460,288")
d.arrow("M150,242 L150,446 L338,446", step=2, sx=150, sy=344, label="browse · chat", lx=246, ly=438)
d.arrow("M130,242 L130,566 L338,566", dashed=True, step=3, sx=130, sy=500, label="sign in", lx=246, ly=558)
d.arrow("M580,446 L658,446")
d.arrow("M900,430 L940,430 L940,206 L978,206", step=4, sx=940, sy=318,
        label="chat + user JWT", lx=928, ly=300, anchor="end")
d.arrow("M1110,242 L1110,288")
d.arrow("M1110,362 L1110,408")
d.arrow("M1240,446 L1290,446 L1290,340 L1318,340", color=C["database"], step=5, sx=1290, sy=400)
d.arrow("M1110,482 L1110,528", dashed=True)
d.arrow("M780,482 L780,528", dashed=True)
d.arrow("M900,470 L930,470 L930,700 L1400,700 L1400,364", color=C["database"],
        label="catalog · cart · orders", lx=1180, ly=692)
d.arrow("M580,856 L658,856", step=6, sx=619, sy=856)
d.arrow("M900,856 L978,856", both=True, step=7, sx=939, sy=856, label="fetch", lx=939, ly=840)
d.arrow("M880,892 L880,914", dashed=True, color=C["security"])
d.arrow("M760,818 L760,740 L1460,740 L1460,364", color=C["database"], step=8, sx=1100, sy=740,
        label="write price snapshot", lx=1240, ly=732)
d.arrow("M1500,818 L1500,364", color=C["database"], label="seed", lx=1510, ly=600, anchor="start")

d.legend(60, 1050, [
    (1, "Browser loads the storefront from CloudFront + S3"), (5, "Tools read/write the store data (Cedar + Guardrails apply)"),
    (2, "Browse, cart and chat requests go through the ALB to the Store API"), (6, "Scheduler triggers the price refresh daily"),
    (3, "Shopper signs in with Cognito"), (7, "Lambda fetches raw vs graded prices (key from Secrets Manager)"),
    (4, "Chat is forwarded to the Phase 1 agent with the shopper's JWT"), (8, "Price snapshots are written to DynamoDB price history"),
], cols=2, colw=620)
d.save("phase2-architecture.svg")
print("ok")
