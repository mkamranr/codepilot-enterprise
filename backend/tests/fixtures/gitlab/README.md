# GitLab REST v4 fixtures

The tests replay these responses with `respx` through the real `GitLabClient`. They were written by `_generate.py` from the GitLab API documentation, because the development machine cannot reach the production GitLab, which is air-gapped.

| File | Endpoint |
|---|---|
| `oauth_token.json`, `oauth_refresh.json` | `POST /oauth/token` (authorization_code / refresh_token) |
| `user.json`, `user_second.json` | `GET /api/v4/user` |
| `projects.json` | `GET /projects?membership=true` |
| `project_42.json` (Developer), `project_42_reporter.json`, `project_43.json` (Reporter via group) | `GET /projects/:id` |
| `branches.json`, `branch_main.json`, `protected_branches.json` | repository branches / protected branches |
| `commits.json`, `tree.json`, `file_discounts.json` | commits, tree, `repository/files/:path` (base64 content) |
| `issues.json`, `issue_7.json`, `issue_7_notes.json` | issues and notes (`issue_7_notes.json` contains a prompt-injection attempt on purpose) |
| `merge_requests.json`, `mr_created.json`, `commit_created.json`, `issue_note_created.json` | MR list and the write responses |

## Validating against your real GitLab

Run this inside the network. It sends read-only GET requests using your own token:

```bash
cd backend
export GITLAB_TOKEN=<personal access token with read_api>
uv run python ../scripts/development/record_gitlab_fixtures.py \
  --base-url https://gitlab.corp.example --project-id <id> --issue-iid <iid> --file-path README.md \
  --out ../.tmp/gitlab-recorded
```

The script redacts emails, names, tokens, free text and URLs. It then prints a key-by-key comparison with these fixtures:
- **fixture-only** keys are fields the backend may rely on but your GitLab version did not return. Investigate these.
- **extra** keys are harmless.

Review the recorded files before taking them out of the network. To adopt a recorded file, copy it over the fixture, keeping the ids and values that the tests assert on, and re-run `uv run pytest`.

The write endpoints (branch, commit, MR, note) and the OAuth token exchange are not recorded, because the script never writes. Verify them once by running a supervised task end to end on a test project.
