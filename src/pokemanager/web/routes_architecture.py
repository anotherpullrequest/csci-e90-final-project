"""Public Architecture tab: the AWS design diagram and what each service does in PokeManager."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from pokemanager.models import User
from pokemanager.web.auth import optional_user

router = APIRouter()

SERVICES = [
    ("CloudFront, ALB and ECS Fargate", "Serve the web app (FastAPI) over HTTPS."),
    ("Amazon Cognito", "Sign-in for collectors and the admin; the role claim comes from a pre-token Lambda."),
    ("Amazon DynamoDB", "Collections, prices, orders, wallets, sessions and every agent decision."),
    ("AWS Lambda and EventBridge Scheduler", "Daily price and front-page refresh jobs, and the Gateway tools."),
    ("Amazon Bedrock (Claude)", "Identifies cards from photos and powers the assistant."),
    ("AgentCore Runtime", "Hosts the collection assistant, called with the user's own token."),
    ("AgentCore Gateway", "Exposes the tools to the assistant; an interceptor loads trusted facts for each call."),
    ("AgentCore Policy (Cedar)", "Allows or denies every tool call; the admin console shows each decision."),
    ("Amazon S3", "Card photo uploads."),
]


@router.get("/architecture", response_class=HTMLResponse)
def architecture(request: Request, user: User | None = Depends(optional_user)):
    return request.app.state.templates.TemplateResponse(request, "architecture.html",
                                                        {"user": user, "services": SERVICES})
