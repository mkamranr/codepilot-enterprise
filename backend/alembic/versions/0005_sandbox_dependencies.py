"""sandbox dependencies: dependency step fields on execution profiles

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-25 09:00:00

Adds the dependency step to execution profiles and fills it in for the four built-in profiles (only where an
administrator has not configured one). The step only runs once Package sources are enabled in Admin Settings
(off by default), so upgrading changes nothing until then.
"""
import json
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PIP = "python -m pip install --user --no-warn-script-location -r "
NPM = "--ignore-scripts --no-audit --no-fund"
DEFAULTS = {
    "Python": {
        "dependency_commands": [{"command": PIP + f, "when_exists": [f]}
                                for f in ("requirements.txt", "requirements-dev.txt", "requirements-test.txt")],
        "dependency_paths": [".codepilot/python"],
        "dependency_key_files": ["requirements*.txt"],
    },
    "Node.js": {
        "dependency_commands": [
            {"command": f"npm ci {NPM}", "when_exists": ["package-lock.json"], "unless_exists": ["node_modules"]},
            {"command": f"npm install {NPM}", "when_exists": ["package.json"],
             "unless_exists": ["package-lock.json", "node_modules"]},
        ],
        "dependency_paths": ["node_modules"],
        "dependency_key_files": ["package.json", "package-lock.json"],
    },
    ".NET": {
        "dependency_commands": [{"command": "dotnet restore", "when_exists": ["*.sln", "*.csproj"]}],
        "dependency_paths": [".codepilot/nuget"],
        "dependency_key_files": ["*.sln", "*.csproj", "Directory.Packages.props", "Directory.Build.props",
                                 "packages.lock.json", "NuGet.Config", "nuget.config"],
    },
    "Java": {
        "dependency_commands": [{"command": "mvn dependency:go-offline -B -q", "when_exists": ["pom.xml"]}],
        "dependency_paths": [".codepilot/m2"],
        "dependency_key_files": ["pom.xml"],
    },
}


def upgrade() -> None:
    for col in ("dependency_commands", "dependency_paths", "dependency_key_files"):
        op.add_column("execution_profiles", sa.Column(col, postgresql.JSONB(), server_default="[]", nullable=False))
    conn = op.get_bind()
    for name, spec in DEFAULTS.items():
        conn.execute(sa.text(
            "UPDATE execution_profiles SET dependency_commands = CAST(:c AS jsonb), "
            "dependency_paths = CAST(:p AS jsonb), dependency_key_files = CAST(:k AS jsonb), "
            "package_install_policy = CASE WHEN package_install_policy = 'deny' THEN 'allow' "
            "ELSE package_install_policy END "
            "WHERE name = :name AND image LIKE 'codepilot/sandbox-%' AND dependency_commands = '[]'::jsonb"),
            {"c": json.dumps(spec["dependency_commands"]), "p": json.dumps(spec["dependency_paths"]),
             "k": json.dumps(spec["dependency_key_files"]), "name": name})


def downgrade() -> None:
    for col in ("dependency_key_files", "dependency_paths", "dependency_commands"):
        op.drop_column("execution_profiles", col)
