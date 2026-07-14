## What & why

<!-- What does this change do, and why? Link any issue. -->

## Checklist
- [ ] Tests added/updated; full suite green locally (`pytest tests/unit -q`)
- [ ] `ruff check app tests` clean
- [ ] Migrations: single head + `alembic upgrade head` works (if schema changed)
- [ ] No secrets committed (env/config from `.env`, which is git-ignored)
- [ ] Org-scoping preserved (reads/writes take `org_id`)
- [ ] Public API contracts the console depends on unchanged, or the change is flagged

## Notes for reviewers

<!-- Anything deferred, risky, or needing follow-up. -->
