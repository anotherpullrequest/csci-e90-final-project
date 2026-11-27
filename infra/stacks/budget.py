import aws_cdk as cdk
from aws_cdk import aws_budgets as budgets
from constructs import Construct


class BudgetStack(cdk.Stack):
    def __init__(self, scope: Construct, id: str, *, email: str, limit_usd: int = 50, **kwargs):
        super().__init__(scope, id, **kwargs)
        budgets.CfnBudget(self, "Monthly", budget=budgets.CfnBudget.BudgetDataProperty(
            budget_type="COST", time_unit="MONTHLY", budget_name="pokemanager-monthly",
            budget_limit=budgets.CfnBudget.SpendProperty(amount=limit_usd, unit="USD")),
            notifications_with_subscribers=[budgets.CfnBudget.NotificationWithSubscribersProperty(
                notification=budgets.CfnBudget.NotificationProperty(
                    comparison_operator="GREATER_THAN", notification_type="ACTUAL", threshold=80,
                    threshold_type="PERCENTAGE"),
                subscribers=[budgets.CfnBudget.SubscriberProperty(subscription_type="EMAIL", address=email)])])
