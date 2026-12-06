"""CDK app: python infra/app.py (via cdk.json). Requires -c budget_email=<address>."""
import os
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT), str(ROOT / "src")):
    if p not in sys.path:
        sys.path.insert(0, p)

import aws_cdk as cdk  # noqa: E402

from infra.stacks.agent import AgentStack  # noqa: E402
from infra.stacks.budget import BudgetStack  # noqa: E402
from infra.stacks.data import DataStack  # noqa: E402
from infra.stacks.identity import IdentityStack  # noqa: E402
from infra.stacks.knowledge import KnowledgeStack  # noqa: E402
from infra.stacks.pipeline import PipelineStack  # noqa: E402
from infra.stacks.web import WebStack  # noqa: E402

DEFAULT_MODEL_ID = "us.anthropic.claude-sonnet-4-6"  # Task 2 spike findings


def build(app: cdk.App) -> SimpleNamespace:
    email = app.node.try_get_context("budget_email")
    if not email:
        raise ValueError("Missing context budget_email: run cdk with -c budget_email=<address>")
    env = cdk.Environment(account=app.node.try_get_context("account") or os.environ.get("CDK_DEFAULT_ACCOUNT"),
                          region="us-east-1")
    model_id = app.node.try_get_context("bedrock_model_id") or DEFAULT_MODEL_ID
    identity = IdentityStack(app, "PokeManagerIdentity", env=env)
    data = DataStack(app, "PokeManagerData", env=env)
    knowledge = KnowledgeStack(app, "PokeManagerKnowledge", env=env)
    pipeline = PipelineStack(app, "PokeManagerPipeline", tables=data.tables, photos_bucket=data.photos_bucket,
                             model_id=model_id, kb_id=knowledge.kb_id, env=env)
    web = WebStack(app, "PokeManagerWeb", user_pool=identity.user_pool, tables=data.tables,
                   photos_bucket=data.photos_bucket, model_id=model_id, env=env)
    agent = AgentStack(app, "PokeManagerAgent", user_pool=identity.user_pool, user_pool_client=web.user_pool_client,
                       tables=data.tables, model_id=model_id, kb_id=knowledge.kb_id, env=env)
    budget = BudgetStack(app, "PokeManagerBudget", email=email, env=env)
    for stack in (identity, data, knowledge, pipeline, web, agent, budget):
        cdk.Tags.of(stack).add("project", "pokemanager")
    return SimpleNamespace(identity=identity, data=data, knowledge=knowledge, pipeline=pipeline, web=web, agent=agent,
                           budget=budget)


if __name__ == "__main__":
    app = cdk.App()
    build(app)
    app.synth()
