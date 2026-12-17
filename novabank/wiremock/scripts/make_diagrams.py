"""Draws the diagrams used in the videos into docs/diagrams/ (SVG and PNG)."""
import pathlib
import subprocess
from xml.sax.saxutils import escape

DOCS = pathlib.Path(__file__).resolve().parents[1] / "docs" / "diagrams"
BG, PANEL, LINE, TXT, MUTE = "#0f1720", "#17212d", "#34475c", "#e6edf3", "#8b9bab"
COL = {"blue": "#4da3ff", "green": "#3fb68b", "amber": "#f0b84d", "red": "#ff6b6b", "violet": "#a78bfa", "grey": "#8b9bab"}


class Svg:
    def __init__(self, w, h, title):
        self.w, self.h, self.parts = w, h, []
        self.text(w / 2, 34, title, size=22, bold=True, anchor="middle")

    def box(self, x, y, w, h, title, sub="", color="blue", fill=PANEL):
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="{fill}" stroke="{COL[color]}" stroke-width="2"/>')
        ty = y + (h / 2 - (8 if sub else -5))
        self.text(x + w / 2, ty, title, size=15, bold=True, anchor="middle")
        if sub:
            for i, line in enumerate(sub.split("\n")):
                self.text(x + w / 2, ty + 19 + i * 15, line, size=12, color=MUTE, anchor="middle")

    def group(self, x, y, w, h, label):
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="none" stroke="{LINE}" stroke-width="1.5" stroke-dasharray="6 5"/>')
        self.text(x + 14, y + 22, label, size=13, color=MUTE, bold=True)

    def line(self, pts, color="grey", dash=False, arrow=True):
        d = ' stroke-dasharray="5 4"' if dash else ""
        for i, (a, b) in enumerate(zip(pts, pts[1:])):
            m = f' marker-end="url(#a{color})"' if arrow and i == len(pts) - 2 else ""
            self.parts.append(f'<line x1="{a[0]}" y1="{a[1]}" x2="{b[0]}" y2="{b[1]}" stroke="{COL[color]}" stroke-width="2"{d}{m}/>')

    def arrow(self, x1, y1, x2, y2, label="", color="grey", dash=False):
        d = ' stroke-dasharray="5 4"' if dash else ""
        self.parts.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{COL[color]}" stroke-width="2"{d} marker-end="url(#a{color})"/>')
        if label:
            self.text((x1 + x2) / 2 + 6, (y1 + y2) / 2 - 6, label, size=12, color=COL[color] if color != "grey" else MUTE)

    def text(self, x, y, s, size=14, bold=False, color=TXT, anchor="start"):
        self.parts.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{700 if bold else 400}" fill="{color}" text-anchor="{anchor}" font-family="Helvetica, Arial, sans-serif">{escape(s)}</text>')

    def save(self, name):
        markers = "".join(f'<marker id="a{k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="{v}"/></marker>' for k, v in COL.items())
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" width="{self.w}" height="{self.h}"><defs>{markers}</defs><rect width="100%" height="100%" fill="{BG}"/>{"".join(self.parts)}</svg>'
        (DOCS / f"{name}.svg").write_text(svg)
        subprocess.run(["rsvg-convert", "-w", str(self.w * 2), str(DOCS / f"{name}.svg"), "-o", str(DOCS / f"{name}.png")], check=True)


def application_architecture():
    s = Svg(1280, 720, "NovaBank LoanAssist: what the product is made of")
    s.box(30, 300, 150, 80, "Customer", "chats about a loan", "blue")
    s.box(30, 440, 150, 80, "Underwriter", "reviews and decides", "violet")
    s.box(240, 340, 210, 120, "Web app and API", "login, chat, rate limit\napplication records\nreview queue", "blue")
    s.box(510, 340, 190, 120, "Coordinator", "runs the steps in order\nrules check the agents", "amber")
    s.group(770, 70, 480, 400, "Specialist agents (each runs on its own)")
    names = [("Intake", "talks to customer"), ("Documents", "ID and payslip"), ("Policy", "finds loan rules"),
             ("Credit", "score, payment, DTI"), ("Compliance", "fraud signals"), ("Decision", "recommends, never approves")]
    for i, (n, d) in enumerate(names):
        s.box(790 + (i % 2) * 225, 105 + (i // 2) * 120, 205, 90, n, d, "green")
    s.group(240, 540, 1010, 150, "Shared services the agents call")
    for i, (n, d, c) in enumerate([("AI model", "reads and reasons", "violet"), ("Tools", "credit, documents, policy,\nfraud, calculators", "green"),
                                    ("Memory", "what the customer said", "blue"), ("Guardrail", "blocks attacks,\nmasks SSN and cards", "red"),
                                    ("Rules in code", "limits and final check", "amber")]):
        s.box(260 + i * 195, 580, 175, 90, n, d, c)
    s.arrow(180, 340, 240, 380, "", "blue"); s.arrow(180, 480, 240, 430, "", "violet")
    s.arrow(450, 400, 510, 400, "", "amber")
    s.arrow(700, 400, 770, 300, "", "amber")
    s.text(735, 440, "calls all six", size=12, color=COL["amber"], anchor="middle")
    s.arrow(345, 340, 790, 130, "", "blue", dash=True)
    s.text(430, 230, "chat goes to Intake first", size=12, color=COL["blue"])
    s.save("application-architecture")


def application_flow():
    s = Svg(1280, 690, "One loan application, step by step")
    steps = [(30, "1. Chat", "customer says amount,\nterm and income", "blue"), (205, "2. Intake", "guardrail checks message,\nagent fills the form", "green")]
    for x, t, d, c in steps: s.box(x, 270, 150, 100, t, d, c)
    s.box(380, 120, 170, 90, "3a. Documents", "ID valid? payslip?", "green")
    s.box(380, 400, 170, 90, "3b. Policy", "which loan rules apply?", "green")
    s.text(465, 305, "3a and 3b run at the same time", size=12, color=MUTE, anchor="middle")
    s.box(590, 270, 150, 100, "4. Credit", "score, rate,\npayment, DTI", "green")
    s.box(775, 270, 150, 100, "5. Compliance", "income gap?\ntoo many applications?", "green")
    s.box(960, 270, 150, 100, "6. Decision", "writes the\nrecommendation", "green")
    s.box(1135, 270, 120, 100, "7. Rules", "check the\nrecommendation", "amber")
    s.box(960, 450, 295, 90, "8. Human underwriter", "approves, rejects or returns", "violet")
    s.box(590, 450, 330, 90, "9. Customer gets a message", "only after the human decides", "blue")
    s.arrow(180, 320, 205, 320); s.arrow(355, 290, 380, 175); s.arrow(355, 350, 380, 445)
    s.arrow(550, 175, 600, 275); s.arrow(550, 445, 600, 365); s.arrow(740, 320, 775, 320)
    s.arrow(925, 320, 960, 320); s.arrow(1110, 320, 1135, 320); s.arrow(1195, 370, 1195, 450, "", "amber")
    s.arrow(960, 495, 920, 495, "", "violet")
    s.box(30, 540, 520, 130, "Safety built into the flow", "Bad document or missing customer: stop early, skip the costly steps.\nModel says approve but rules say no: the rules win.\nAny agent calls a tool it is not allowed: denied and logged.\nThe model can never approve a loan. Only the human can.", "red")
    s.save("application-flow")


def infrastructure():
    s = Svg(1400, 900, "Where it runs on AWS (built by hand in the console)")
    s.group(20, 55, 1360, 830, "Your AWS account, us-east-1")
    s.box(40, 150, 160, 80, "Customer and", "underwriter (browser)", "blue")
    s.group(240, 95, 260, 250, "EC2, Amazon Linux 2023")
    s.box(260, 125, 220, 65, "Web app and API", "Python, port 8000, systemd", "blue")
    s.box(260, 198, 220, 65, "Heartbeat and numbers", "metrics and live switches", "blue")
    s.box(260, 271, 220, 65, "WireMock in Docker", "credit, fraud, documents (port 8080)", "violet")
    s.group(560, 95, 400, 250, "AgentCore Runtime: 7 runtimes, 7 zips, 7 IAM roles")
    s.box(580, 170, 140, 80, "Coordinator", "its own zip", "amber")
    for i, n in enumerate(["intake", "document", "policy", "credit", "compliance", "decision"]):
        s.box(745 + (i % 2) * 100, 130 + (i // 2) * 55, 95, 44, n, "", "green")
    s.text(580, 325, "Each runtime writes its own logs and traces.", size=12, color=MUTE)
    s.box(560, 375, 200, 70, "S3 bucket", "8 zips: 7 agents + tools", "grey")
    s.box(1020, 95, 170, 70, "Bedrock", "Nova Lite model", "violet")
    s.box(1210, 95, 150, 70, "Guardrail", "attacks, SSN, cards", "red")
    s.box(1020, 195, 170, 70, "Gateway", "one door to the tools", "green")
    s.box(1210, 195, 150, 70, "Tools Lambda", "6 tools\ninside a VPC", "green")
    s.box(1020, 295, 170, 70, "Cognito", "login for the Gateway", "amber")
    s.box(1210, 295, 150, 70, "Secrets Manager", "Gateway client secret", "red")
    s.box(1020, 395, 170, 70, "Memory", "chat history", "blue")
    s.box(1210, 395, 150, 70, "IAM roles", "one per agent + tools", "red")
    s.group(40, 500, 1320, 360, "Monitoring")
    s.box(60, 560, 200, 80, "CloudWatch metrics", "namespace NovaBank", "blue")
    s.box(300, 560, 180, 80, "5 alarms", "one per problem", "amber")
    s.box(520, 560, 180, 80, "Email (SNS)", "tells you something is wrong", "blue")
    s.box(740, 560, 230, 80, "You", "open the guide, find the cause,\nfix it, prove it", "violet")
    s.box(60, 700, 200, 80, "Dashboard", "traffic, cost, errors", "blue")
    s.box(300, 700, 220, 80, "Logs and traces", "per agent, per application", "blue")
    s.box(560, 700, 200, 80, "Budget alert", "email at 80% of $50", "amber")
    s.box(800, 700, 240, 80, "Parameter Store", "live switches, changed by hand", "violet")
    s.arrow(200, 190, 260, 160, "", "blue")
    s.arrow(480, 160, 580, 200, "", "amber")
    s.arrow(660, 375, 660, 345, "", "grey")
    s.arrow(960, 150, 1020, 130, "", "violet")
    s.arrow(1190, 130, 1210, 130, "", "red")
    s.arrow(960, 230, 1020, 230, "", "green")
    s.arrow(1190, 230, 1210, 230, "", "green")
    s.arrow(1105, 265, 1105, 295, "", "amber")
    s.arrow(1190, 330, 1210, 330, "", "red", dash=True)
    s.arrow(960, 335, 1020, 430, "", "blue")
    s.arrow(330, 345, 160, 560, "", "blue"); s.text(262, 472, "numbers every minute", size=12, color=COL["blue"])
    s.arrow(260, 600, 300, 600); s.arrow(480, 600, 520, 600, "", "amber"); s.arrow(700, 600, 740, 600, "", "blue")
    s.line([(1360, 240), (1372, 240), (1372, 482), (400, 482), (400, 340)], "violet", dash=True)
    s.text(780, 476, "Tools Lambda asks WireMock on the EC2 instance (private IP, port 8080)", size=12, color=COL["violet"], anchor="middle")
    s.save("infrastructure")


def sequence():
    lanes = [("Customer", "chats", "blue"), ("Underwriter", "reviews", "violet"), ("Web app", "API", "blue"),
             ("Intake", "agent", "green"), ("Coordinator", "runs the steps", "amber"), ("Documents", "agent", "green"),
             ("Policy", "agent", "green"), ("Credit", "agent", "green"), ("Compliance", "agent", "green"),
             ("Decision", "agent", "green"), ("Tools", "Gateway + Lambda", "green"),
             ("WireMock", "outside services", "violet"), ("Model", "Nova Lite", "violet")]
    C, U, W, IN, CO, DO, PO, CR, CM, DE, TO, WM, MO = range(13)
    X0, DX = 100, 150
    def x(i): return X0 + i * DX
    ops = [
        ("phase", "A. Chat and intake"),
        ("msg", C, W, "1. asks for a loan", "blue", False),
        ("self", W, "2. saves the message in Memory", "blue"),
        ("msg", W, IN, "3. invoke Intake", "blue", False),
        ("self", IN, "4. Guardrail checks the message", "red"),
        ("msg", IN, MO, "5. what are amount, term, income?", "violet", False),
        ("msg", MO, IN, "answer", "violet", True),
        ("msg", IN, W, "6. form is complete (READY)", "grey", True),
        ("self", W, "7. rate limit, saves the application", "blue"),
        ("phase", "B. The checks (Coordinator, one agent at a time or in parallel)"),
        ("msg", W, CO, "8. invoke Coordinator", "amber", False),
        ("begin", "par", "at the same time"),
        ("msg", CO, DO, "9a. check documents", "amber", False),
        ("msg", CO, PO, "9b. find loan rules", "amber", False),
        ("msg", DO, TO, "get_documents", "green", False),
        ("msg", TO, WM, "GET document service", "violet", False),
        ("msg", WM, TO, "documents", "violet", True),
        ("msg", PO, TO, "search_policy (local files)", "green", False),
        ("msg", DO, CO, "ID ok, income verified", "grey", True),
        ("msg", PO, CO, "loan rules", "grey", True),
        ("end",),
        ("begin", "opt", "only if the documents are OK, otherwise skipped to save cost"),
        ("msg", CO, CR, "10. check credit", "amber", False),
        ("msg", CR, TO, "get_credit_profile", "green", False),
        ("msg", TO, WM, "GET credit bureau", "violet", False),
        ("msg", WM, TO, "score", "violet", True),
        ("msg", CR, TO, "calculate payment and DTI", "green", False),
        ("msg", CR, CO, "score, payment, DTI", "grey", True),
        ("msg", CO, CM, "11. check fraud signals", "amber", False),
        ("msg", CM, TO, "check_fraud_signals", "green", False),
        ("msg", TO, WM, "GET fraud screening", "violet", False),
        ("msg", WM, TO, "velocity", "violet", True),
        ("msg", CM, CO, "income gap? too many applications?", "grey", True),
        ("end",),
        ("msg", CO, DE, "12. recommend", "amber", False),
        ("msg", DE, MO, "reasons and draft letter", "violet", False),
        ("msg", MO, DE, "answer", "violet", True),
        ("self", DE, "Guardrail hides SSN and cards", "red"),
        ("msg", DE, CO, "recommendation + draft letter", "grey", True),
        ("self", CO, "13. rules check it. If they disagree, the rules win", "amber"),
        ("msg", CO, W, "result", "grey", True),
        ("phase", "C. After the checks: a human decides"),
        ("self", W, "14. saves it as waiting for review", "blue"),
        ("msg", W, C, "15. draft letter (the recommendation is hidden)", "grey", True),
        ("msg", U, W, "16. opens the review queue", "violet", False),
        ("msg", W, U, "application, reasons, steps", "grey", True),
        ("msg", U, W, "17. approve, reject or return", "violet", False),
        ("note", "Only the human underwriter can approve. The model and the agents never can."),
    ]
    STEP = {"msg": 40, "self": 44, "phase": 58, "begin": 30, "end": 14, "note": 60}
    top = 140
    y, placed = top, []
    for op in ops:
        y += STEP[op[0]] if op[0] != "phase" else STEP["phase"]
        placed.append((op, y))
    H = y + 80
    s = Svg(2000, H, "One loan application: who talks to whom, in time order")
    back, front = [], []
    for i, (n, sub, c) in enumerate(lanes):
        back.append(f'<line x1="{x(i)}" y1="{top - 8}" x2="{x(i)}" y2="{H - 40}" stroke="{LINE}" stroke-width="1.5" stroke-dasharray="4 5"/>')
    def label(cx, ly, txt, color=TXT, size=12, anchor="middle", bold=False):
        w = len(txt) * (size * 0.56) + 8
        lx = cx - w / 2 if anchor == "middle" else cx - 4
        front.append(f'<rect x="{lx:.0f}" y="{ly - size - 1}" width="{w:.0f}" height="{size + 6}" rx="3" fill="{BG}" opacity="0.92"/>')
        s.parts, keep = front, s.parts
        s.text(cx, ly, txt, size=size, color=color, anchor=anchor, bold=bold)
        s.parts = keep
    frames = []; stack = []
    for op, yy in placed:
        k = op[0]
        if k == "phase":
            front.append(f'<line x1="14" y1="{yy - 14}" x2="1986" y2="{yy - 14}" stroke="{LINE}" stroke-width="1"/>')
            label(20, yy + 2, op[1], color=COL["amber"], size=15, anchor="start", bold=True)
        elif k == "msg":
            _, a, b, txt, col, dash = op
            d = ' stroke-dasharray="5 4"' if dash else ""
            off = 5 if b > a else -5
            front.append(f'<line x1="{x(a)}" y1="{yy}" x2="{x(b) - off}" y2="{yy}" stroke="{COL[col]}" stroke-width="2"{d} marker-end="url(#a{col})"/>')
            label((x(a) + x(b)) / 2, yy - 6, txt, color=MUTE if col == "grey" else COL[col])
        elif k == "self":
            _, a, txt, col = op
            front.append(f'<path d="M{x(a)} {yy - 8} H{x(a) + 38} V{yy + 8} H{x(a) + 5}" fill="none" stroke="{COL[col]}" stroke-width="2" marker-end="url(#a{col})"/>')
            label(x(a) + 46, yy + 5, txt, color=COL[col], anchor="start")
        elif k == "begin":
            stack.append((op[1], op[2], yy - 22))
        elif k == "end":
            kind, txt, y0 = stack.pop()
            frames.append((kind, txt, y0, yy + 2))
        elif k == "note":
            nx, nw = x(WM) - 160, 760
            front.append(f'<rect x="{x(IN) - 60}" y="{yy - 4}" width="{x(MO) - x(IN) + 120}" height="40" rx="8" fill="{PANEL}" stroke="{COL["red"]}" stroke-width="2"/>')
            s.parts, keep = front, s.parts
            s.text((x(IN) + x(MO)) / 2, yy + 22, op[1], size=15, bold=True, anchor="middle")
            s.parts = keep
    for kind, txt, y0, y1 in frames:
        back.append(f'<rect x="{x(CO) - 70}" y="{y0}" width="{x(WM) - x(CO) + 140}" height="{y1 - y0}" rx="8" fill="none" stroke="{COL["amber"]}" stroke-width="1.5" stroke-dasharray="6 4"/>')
        tx = f"{kind}: {txt}"
        back.append(f'<text x="{x(CO) - 62}" y="{y0 + 14}" font-size="12" font-weight="700" fill="{COL["amber"]}" font-family="Helvetica, Arial, sans-serif">{escape(tx)}</text>')
    head = []
    s.parts, keep = head, s.parts
    for i, (n, sub, c) in enumerate(lanes):
        s.box(x(i) - 65, 62, 130, 60, n, sub, c)
    s.parts = keep
    s.parts.extend(back + head + front)
    s.save("application-sequence")


def troubleshooting_loop():
    s = Svg(1400, 640, "When something goes wrong: how you find it and fix it")
    steps = [("1. Alarm email", "which alarm?\nthat names the area", "amber"), ("2. Dashboard", "what moved?\nsince which minute?", "blue"),
             ("3. Which part?", "failed application,\nweb app log, trace", "blue"), ("4. What changed?", "versions, settings,\nCloudTrail history", "violet"),
             ("5. Fix by hand", "roll back or\nundo the change", "green"), ("6. Prove it", "test request, graph\nback to normal, alarm OK", "green")]
    for i, (n, d, c) in enumerate(steps):
        s.box(30 + i * 225, 90, 195, 100, n, d, c)
        if i < 5:
            s.arrow(225 + i * 225, 140, 255 + i * 225, 140, "", c)
    s.group(30, 250, 1340, 230, "The four practice incidents (guides 06 to 09)")
    cards = [("Agent is down", "A bad version cannot start.\nAlarm: workflow-errors\nFix: roll back or correct the version", "red"),
             ("Tools unreachable", "The tools Lambda is throttled.\nAlarm: workflow-errors\nFix: remove the concurrency limit", "red"),
             ("Model blocked", "A Deny policy on the agent role.\nAlarm: chat-errors\nFix: remove the policy", "red"),
             ("Slow or costly", "No errors, only numbers move.\nAlarm: latency-high, token-spike\nFix: remove the cause", "amber")]
    for i, (n, d, c) in enumerate(cards):
        s.box(55 + i * 330, 290, 305, 160, n, d, c)
    s.group(30, 520, 1340, 90, "In production")
    s.text(55, 575, "Contain first, fix second.   Ask what changed at that minute.   Roll back before you investigate.   Silence from a busy agent is a finding.", size=14)
    s.save("troubleshooting-loop")


DOCS.mkdir(parents=True, exist_ok=True)
application_architecture(); application_flow(); sequence(); infrastructure(); troubleshooting_loop()
print("diagrams written to docs/diagrams/")
