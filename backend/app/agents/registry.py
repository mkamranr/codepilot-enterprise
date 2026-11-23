"""Built-in tool sets per agent. Administrators may narrow (never widen) an agent's tools."""

AGENT_TOOLS: dict[str, list[str]] = {
    "repository_analyzer": ["read_repository_snapshot"],
    "issue_investigator": ["read_issue", "search_repository"],
    "architecture_agent": ["search_repository", "read_file"],
    "planning_agent": ["read_file"],
    "coding_agent": ["read_file", "write_file", "delete_file"],
    "testing_agent": ["run_sandbox_commands"],
    "review_agent": ["read_diff", "read_file"],
    "gitlab_agent": ["create_branch", "create_commit", "create_merge_request", "comment_on_issue"],
}
