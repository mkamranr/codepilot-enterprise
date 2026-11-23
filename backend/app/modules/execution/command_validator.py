"""Validation of commands before they are run inside a sandbox (defence in depth; the sandbox is the boundary).

Commands are tokenised with shlex and executed as an argv list — never through a shell — so shell
metacharacters are rejected outright.
"""

import fnmatch
import re
import shlex
from dataclasses import dataclass
from typing import Literal

from app.core.exceptions import ValidationError

SHELL_META = re.compile(r"[;&|`$<>\n\r\\]|\$\(")
DENIED_BINARIES = {"curl", "wget", "nc", "ncat", "netcat", "ssh", "scp", "sftp", "ftp", "telnet", "docker",
                   "kubectl", "sudo", "su", "chmod", "chown", "mount", "dd", "mkfs", "rm", "bash", "sh", "zsh",
                   "powershell", "pwsh", "python -c", "node -e", "eval", "git"}
INSTALL_PATTERNS = ["pip install*", "pip3 install*", "python -m pip install*", "npm install*", "npm ci*", "npm i *",
                    "yarn install*", "yarn add*", "pnpm install*", "pnpm add*", "dotnet restore*", "dotnet add*",
                    "mvn dependency*", "gradle dependencies*", "uv sync*", "uv pip install*", "poetry install*"]


@dataclass
class CommandDecision:
    command: str
    argv: list[str]
    status: Literal["allowed", "approval", "denied"]
    reason: str


def validate_template(template: str) -> None:
    if not template or len(template) > 500:
        raise ValidationError("Command templates must be 1-500 characters.")
    if SHELL_META.search(template.replace("*", "")):
        raise ValidationError(f"Shell metacharacters are not allowed in command templates: {template!r}")


def _binary_denied(argv: list[str]) -> bool:
    first = argv[0].rsplit("/", 1)[-1]
    joined2 = " ".join(argv[:2])
    return first in DENIED_BINARIES or joined2 in DENIED_BINARIES


def classify(command: str, *, allowed_templates: list[str], package_install_policy: str = "deny",
             network_enabled: bool = False) -> CommandDecision:
    command = command.strip()
    if not command or len(command) > 1000:
        return CommandDecision(command, [], "denied", "Empty or overly long command.")
    if SHELL_META.search(command):
        return CommandDecision(command, [], "denied", "Shell metacharacters are not permitted.")
    try:
        argv = shlex.split(command)
    except ValueError:
        return CommandDecision(command, [], "denied", "Command could not be parsed.")
    if any(a.startswith("/") and not a.startswith("/workspace") for a in argv[1:]) or any(".." in a for a in argv):
        return CommandDecision(command, argv, "denied", "Paths outside the workspace are not permitted.")
    if _binary_denied(argv):
        return CommandDecision(command, argv, "denied", f"'{argv[0]}' is not permitted in the sandbox.")
    normalized = " ".join(argv)
    if any(fnmatch.fnmatch(normalized, p) for p in INSTALL_PATTERNS):
        if package_install_policy == "deny":
            return CommandDecision(command, argv, "denied", "Package installation is disabled by policy.")
        if not network_enabled:
            return CommandDecision(command, argv, "denied",
                                   "Package installation requires a network-enabled execution profile.")
        if package_install_policy == "approval":
            return CommandDecision(command, argv, "approval", "Package installation requires approval.")
        return CommandDecision(command, argv, "allowed", "Package installation allowed by policy.")
    if any(fnmatch.fnmatch(normalized, t) for t in allowed_templates):
        return CommandDecision(command, argv, "allowed", "Matches an allowed command template.")
    return CommandDecision(command, argv, "approval", "Command is not in the execution profile allow-list.")
