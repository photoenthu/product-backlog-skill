# skills/new-product-backlog/scripts/factory_doors.py
"""The one-way-door check: does an item touch a class of change that cannot
be taken back? Pure code, pure stdlib, no git and no model.

A door is {"name", "words", "paths"}. A word or phrase matches a whole word
in the item's name, description (without the factory brief) or notes, in
any case. A path pattern matches one of the item's likely files. The first
door in list order that matches wins.

This check reads words. It flags some safe items and misses an item that
never names the dangerous thing. The check on the finished diff (a later
sub-project) uses the same list.
"""
from __future__ import annotations

import copy
import fnmatch
import re

import factory_stages as stages     # without_brief, at call time only

DEFAULT_DOORS = [
    {"name": "schema",
     "words": ["schema", "schemas", "migrate", "migrates", "migrated", "migrating",
               "migration", "migrations", "alter table", "drop table", "add column",
               "drop column", "rename column", "foreign key", "backfill"],
     "paths": ["**/migrations/**", "**/migration/**", "**/alembic/**", "*.sql",
               "**/schema.*", "*.schema.json"]},
    {"name": "data-deletion",
     "words": ["delete", "deletes", "deleted", "deleting", "deletion", "purge", "purges",
               "purging", "wipe", "wipes", "truncate", "erase", "hard delete",
               "remove data", "drop data", "retention"],
     "paths": []},
    {"name": "credentials",
     "words": ["credential", "credentials", "secret", "secrets", "password", "passwords",
               "api key", "api keys", "access token", "auth token", "refresh token",
               "private key", "ssh key", "oauth", "login", "log in", "sign in",
               "authentication", "keychain"],
     "paths": [".env", ".env.*", "*.pem", "*.key", "credentials*", "secrets*",
               "**/auth/**"]},
    {"name": "money",
     "words": ["money", "billing", "invoice", "invoices", "payment", "payments", "pay",
               "payout", "refund", "refunds", "subscription", "subscriptions", "pricing",
               "price", "prices", "stripe", "paypal", "checkout", "credit card",
               "purchase", "purchases"],
     "paths": ["**/billing/**", "**/payments/**"]},
    {"name": "public-interface",
     "words": ["public api", "api", "apis", "endpoint", "endpoints", "cli", "command line",
               "subcommand", "webhook", "webhooks", "sdk", "breaking change",
               "backward compatible", "backwards compatible", "deprecate", "deprecated",
               "file format"],
     "paths": ["openapi.*", "swagger.*", "*.proto", "**/api/**"]},
    {"name": "deploy",
     "words": ["deploy", "deploys", "deployed", "deploying", "deployment", "deployments",
               "release", "releases", "releasing", "publish", "publishing", "ci",
               "continuous integration", "github actions", "rollout", "rollback",
               "dockerfile", "kubernetes", "terraform"],
     "paths": [".github/**", ".gitlab-ci.yml", ".circleci/**", "Jenkinsfile",
               "azure-pipelines.yml", "Dockerfile", "docker-compose*.yml", "*.tf",
               "**/k8s/**", "**/helm/**", "Procfile", "fly.toml", "vercel.json",
               "netlify.toml"]},
    {"name": "dependencies",
     "words": ["new dependency", "new dependencies", "add a dependency", "add dependency",
               "third-party library", "third-party package", "npm install", "pip install",
               "pypi", "vendored", "lockfile", "lock file"],
     "paths": ["requirements*.txt", "pyproject.toml", "setup.py", "setup.cfg", "Pipfile",
               "Pipfile.lock", "poetry.lock", "uv.lock", "package.json",
               "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "Gemfile",
               "Gemfile.lock", "go.mod", "go.sum", "Cargo.toml", "Cargo.lock", "pom.xml",
               "build.gradle"]},
    {"name": "agent-settings",
     "words": ["claude.md", "agents.md", "hook", "hooks", "launchd", "launch agent",
               "plist", "settings.json", "mcp", "mcp server", "permissions",
               "agent settings", "crontab"],
     "paths": [".claude/**", "**/.claude/**", "CLAUDE.md", "AGENTS.md", ".mcp.json",
               "*.plist", "**/LaunchAgents/**", ".husky/**", ".pre-commit-config.yaml"]},
]
"""The built-in doors, in the order they are checked. A config door of the
same name replaces one; other config doors are checked after these."""

_ALNUM = r"[^\W_]"                  # a letter or a digit: what a word is made of
_JOIN = r"[\s\-_/]+"                # what may stand between the words of a phrase
_SPLIT = re.compile(r"[\s\-_/]+")


def active(cfg: dict) -> list:
    """The doors in force: the defaults, each replaced by a config door of
    the same name, then the other config doors in their order. Copies."""
    mine = list((cfg or {}).get("oneWayDoors") or [])
    named = {door.get("name"): door for door in mine if isinstance(door, dict)}
    found = [copy.deepcopy(named.get(door["name"], door)) for door in DEFAULT_DOORS]
    defaults = {door["name"] for door in DEFAULT_DOORS}
    found.extend(copy.deepcopy(door) for door in mine
                 if isinstance(door, dict) and door.get("name") not in defaults)
    return found


def _word_re(word: str):
    """A whole-word pattern for `word`, or None for a blank one. Spaces,
    hyphens, underscores and slashes inside a phrase match any run of them."""
    parts = [p for p in _SPLIT.split(word.strip()) if p]
    if not parts:
        return None
    body = _JOIN.join(re.escape(p) for p in parts)
    return re.compile(f"(?<!{_ALNUM}){body}(?!{_ALNUM})", re.IGNORECASE)


def _segments(text: str) -> list:
    return [s for s in text.split("/") if s and s != "."]


def _pattern_segments(pattern: str):
    """The segments to match, or None for a blank pattern. No slash: a file
    name at any depth. A trailing slash: everything inside that folder.
    Otherwise from the repository root."""
    pattern = pattern.strip()
    if not pattern:
        return None
    folder = pattern.endswith("/")
    parts = _segments(pattern)
    if not parts:
        return None
    if len(parts) == 1 and not folder and "/" not in pattern.strip("/"):
        parts = ["**"] + parts
    if folder:
        parts = parts + ["**"]
    return parts


def path_matches(pattern: str, path: str) -> bool:
    """Whether `path` (relative to the repository) matches `pattern`: fnmatch
    per segment, case-sensitive, with ** for any number of folders. Never
    raises: a pattern fnmatch cannot read matches nothing."""
    pat = _pattern_segments(pattern) if isinstance(pattern, str) else None
    parts = _segments(path) if isinstance(path, str) else []
    if pat is None or not parts:
        return False
    seen = {}

    def walk(i, j):                 # pattern from i, path from j; memoised
        key = (i, j)
        if key not in seen:
            if i == len(pat):
                seen[key] = j == len(parts)
            elif pat[i] == "**":
                seen[key] = walk(i + 1, j) or (j < len(parts) and walk(i, j + 1))
            else:
                try:
                    ok = j < len(parts) and fnmatch.fnmatchcase(parts[j], pat[i])
                except (re.error, ValueError, TypeError):
                    ok = False
                seen[key] = ok and walk(i + 1, j + 1)
        return seen[key]

    return walk(0, 0)


def match(item: dict, paths: list, door_list: list):
    """{"name", "matched"} for the first door in `door_list` that `item` or
    one of its likely files `paths` matches, else None. Within a door the
    words come first (name, description without the factory brief, notes),
    then the paths."""
    texts = [("name", str(item.get("name") or "")),
             ("description", stages.without_brief(str(item.get("description") or ""))),
             ("notes", str(item.get("notes") or ""))]
    paths = [p for p in paths or [] if isinstance(p, str)]
    for door in door_list:
        if not isinstance(door, dict):
            continue
        for word in door.get("words") or []:
            found = _word_re(word) if isinstance(word, str) else None
            if found is None:
                continue
            for where, text in texts:
                if found.search(text):
                    return {"name": str(door.get("name")),
                            "matched": f'word "{word.strip()}" in the {where}'}
        for pattern in door.get("paths") or []:
            for path in paths:
                if path_matches(pattern, path):
                    return {"name": str(door.get("name")), "matched": f"path {path}"}
    return None
