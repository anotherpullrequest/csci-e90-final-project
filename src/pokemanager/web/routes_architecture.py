"""Public Architecture tab: clickable AWS diagrams and what each service does in PokeManager."""
import json
from importlib.resources import files

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from pokemanager.gateway.rules import REQUIRED_FACTS, RULE_TEXT, RULES, kebab
from pokemanager.models import User
from pokemanager.web.auth import optional_user

router = APIRouter()

# Drawer content for every clickable box, zone label, sequence participant and message:
# {"zones": {...}, "icons": {...}, "details": {id: {zone, title, stack, what, r, kv, files, next}}}.
DIAGRAM = json.loads(files("pokemanager.web").joinpath("architecture_details.json").read_text(encoding="utf-8"))

SERVICES = [
    ("AI", ["Bedrock: Claude vision (identify, pre-grade) and reasoning",
            "AgentCore Runtime: the collection assistant (Strands)",
            "AgentCore Gateway: tools behind request and response interceptors",
            "AgentCore Policy: Cedar allow / deny on every tool call",
            "Bedrock Knowledge Base: grading standards on S3 Vectors, Titan embeddings"]),
    ("Application", ["CloudFront, ALB, ECS Fargate: the FastAPI web app",
                     "Amazon Cognito: sign-in, collector and admin roles",
                     "Lambda, Step Functions, EventBridge: the photo pipeline",
                     "EventBridge Scheduler: daily price and front-page refresh"]),
    ("Data and operations", ["Amazon S3: card photos", "Amazon DynamoDB: collections, orders, decisions",
                             "CloudWatch: logs and agent traces", "AWS CDK (Python), AWS Budgets alert"]),
]


@router.get("/architecture", response_class=HTMLResponse)
def architecture(request: Request, user: User | None = Depends(optional_user)):
    return request.app.state.templates.TemplateResponse(request, "architecture.html",
                                                        {"user": user, "services": SERVICES, "rules": rule_rows(),
                                                         "diagram": DIAGRAM})


def rule_rows() -> list[tuple[str, str, str]]:
    """(rule id, tools, plain sentence) for every Cedar forbid, in policy order."""
    rows = [(kebab(r.name), " · ".join(r.tools), RULE_TEXT[r.name]) for r in RULES]
    return rows + [("missing-facts", " · ".join(sorted(REQUIRED_FACTS)), RULE_TEXT["missing_facts"])]
