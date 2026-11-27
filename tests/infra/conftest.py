from types import SimpleNamespace

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Template


@pytest.fixture(scope="session")
def stacks():
    from infra.app import build
    app = cdk.App(context={"budget_email": "you@example.com", "account": "123456789012"})
    return build(app)


@pytest.fixture(scope="session")
def templates(stacks):
    return SimpleNamespace(**{name: Template.from_stack(stack) for name, stack in vars(stacks).items()})
