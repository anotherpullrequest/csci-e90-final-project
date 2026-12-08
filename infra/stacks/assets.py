"""Paths kept out of every Docker asset context (secrets, local state, large unrelated files)."""
ASSET_EXCLUDES = [".env", ".env.*", "*.pem", "cdk.out", ".venv", ".git", "spikes", "docs", "tests", "**/__pycache__",
                  ".superpowers", "*.pdf", "build", "diagrams", ".demo-password", "images_to_upload"]
