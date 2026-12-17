# skills/new-product-backlog/scripts/factory_doors.py
"""The one-way-door check: does an item touch a class of change that cannot
be taken back? Pure code, pure stdlib, no git and no model.

A door is {"name", "words", "paths"}. A word or phrase matches a whole word
in the item's name, description (without the factory brief) or notes, in
any case, and also with s or es on its last word. A path pattern matches
one of the item's likely files, in any case, once the path is normalised.
The first door in list order that matches wins.

This check reads words. It flags some safe items and misses an item that
never names the dangerous thing. The check on the finished diff (a later
sub-project) uses the same list.
"""
from __future__ import annotations

import copy
import fnmatch
import posixpath
import re

import factory_stages as stages     # without_brief, at call time only

DEFAULT_DOORS = [
    {"name": "schema",
     "words": ["schema", "database", "migrate", "migrated", "migrating", "migration",
               "alter table", "create table", "drop table", "new table", "add a table",
               "add column", "add a column", "drop column", "rename column", "create index",
               "drop index", "foreign key", "backfill"],
     "paths": ["**/migrations/**", "**/migration/**", "**/alembic/**", "*.sql",
               "**/schema.*", "*.schema.json"]},
    {"name": "data-deletion",
     "words": ["delete", "deleted", "deleting", "deletion", "purge", "purging", "wipe",
               "wiped", "wiping", "truncate", "truncated", "erase", "overwrite",
               "overwritten", "overwriting", "destroy", "destroyed", "hard delete",
               "remove data", "drop data", "retention", "rewrite history", "reset --hard"],
     "paths": []},
    {"name": "credentials",
     "words": ["credential", "secret", "password", "auth", "oauth", "authentication",
               "authorization", "api key", "access token", "auth token", "refresh token",
               "bearer token", "api token", "session token", "private key", "ssh key",
               "env var", "environment variable", "login", "log in", "sign in", "keychain"],
     "paths": [".env", ".env.*", "*.pem", "*.key", "credentials*", "secrets*",
               "**/auth/**"]},
    {"name": "money",
     "words": ["money", "billing", "invoice", "payment", "pay", "payout", "refund",
               "subscription", "pricing", "price", "stripe", "paypal", "checkout",
               "credit card", "purchase"],
     "paths": ["**/billing/**", "**/payments/**"]},
    {"name": "public-interface",
     "words": ["public api", "api", "endpoint", "cli", "command line", "subcommand",
               "webhook", "sdk", "breaking change", "backward compatible",
               "backwards compatible", "deprecate", "deprecated", "file format"],
     "paths": ["openapi.*", "swagger.*", "*.proto", "**/api/**"]},
    {"name": "deploy",
     "words": ["deploy", "deployed", "deploying", "deployment", "release", "releasing",
               "publish", "publishing", "ci", "continuous integration", "github actions",
               "rollout", "rollback", "dockerfile", "kubernetes", "terraform", "git push",
               "force push", "force pushed", "push to main", "merge to main",
               "version bump", "cron", "cron job"],
     "paths": [".github/**", ".gitlab-ci.yml", ".circleci/**", "Jenkinsfile",
               "azure-pipelines.yml", "Dockerfile", "docker-compose*.yml", "*.tf",
               "**/k8s/**", "**/helm/**", "Procfile", "fly.toml", "vercel.json",
               "netlify.toml"]},
    {"name": "dependencies",
     "words": ["new dependency", "new dependencies", "add a dependency", "add dependency",
               "upgrade the dependency", "upgrade a dependency", "upgrade dependencies",
               "upgrade the dependencies", "update the dependency", "update dependencies",
               "update the dependencies", "bump the dependency", "bump the version of",
               "pin the version of", "pin the dependency", "dependency upgrade",
               "add a package", "new package", "third-party library", "third-party package",
               "npm install", "pip install", "pypi", "vendored", "lockfile", "lock file"],
     "paths": ["requirements*.txt", "pyproject.toml", "setup.py", "setup.cfg", "Pipfile",
               "Pipfile.lock", "poetry.lock", "uv.lock", "package.json",
               "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "Gemfile",
               "Gemfile.lock", "go.mod", "go.sum", "Cargo.toml", "Cargo.lock", "pom.xml",
               "build.gradle"]},
    {"name": "agent-settings",
     "words": ["claude.md", "agents.md", "hook", "launchd", "launch agent", "plist",
               "settings.json", "mcp", "mcp server", "permissions", "agent settings",
               "crontab"],
     "paths": [".claude/**", "**/.claude/**", "CLAUDE.md", "AGENTS.md", ".mcp.json",
               "*.plist", "**/LaunchAgents/**", ".husky/**", ".pre-commit-config.yaml"]},
]
"""The built-in doors, in the order they are checked. A config door of the
same name replaces one; other config doors are checked after these. Each
word also matches with s or es on its last word, so no plural is listed."""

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
    hyphens, underscores and slashes inside a phrase match any run of them.
    The last word may end in s or es ("access tokens", "credit cards")."""
    parts = [p for p in _SPLIT.split(word.strip()) if p]
    if not parts:
        return None
    body = _JOIN.join(re.escape(p) for p in parts) + "(?:e?s)?"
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
    per segment, in any case, with ** for any number of folders. The path is
    normalised first, so src/../.github/x is .github/x. Never raises: a
    pattern fnmatch cannot read matches nothing."""
    pat = _pattern_segments(pattern.lower()) if isinstance(pattern, str) else None
    parts = (_segments(posixpath.normpath(path).lower())
             if isinstance(path, str) and path.strip() else [])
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


def _texts(item: dict, prefix: str) -> list:
    return [(prefix + "name", str(item.get("name") or "")),
            (prefix + "description",
             stages.without_brief(str(item.get("description") or ""))),
            (prefix + "notes", str(item.get("notes") or ""))]


def match(item: dict, paths: list, door_list: list, groomed=None):
    """{"name", "matched"} for the first door in `door_list` that `item` or
    one of its likely files `paths` matches, else None. Within a door the
    words come first (name, description without the factory brief, notes),
    then the paths. `groomed`, the item with a groom's waiting changes, is
    searched too, after the item itself: a rewrite can add a match, never
    take one away."""
    texts = _texts(item, "")
    if groomed is not None:
        texts += _texts(groomed, "groomed ")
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
