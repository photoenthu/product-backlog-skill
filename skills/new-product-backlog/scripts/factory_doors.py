# skills/new-product-backlog/scripts/factory_doors.py
"""The one-way-door check: does an item touch a class of change that cannot
be taken back? Pure code, pure stdlib, no git and no model.

A door is {"name", "words", "paths"}. A word or phrase matches a whole word
in the item's name, description (without the factory brief) or notes, in
any case. Its last word also matches with s or es, and with ies when it
ends in a consonant and y ("dependency", "dependencies"). Up to two other
words may stand between the words of a phrase, inside one sentence, so
"drop table" matches "drop the users table". Config doors use the same
matcher, so these rules apply to a project's own words too. A path pattern matches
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
import factory_store as store       # fold_name, instruction_mode

DEFAULT_DOORS = [
    {"name": "schema",
     "words": ["schema", "database", "migrate", "migrated", "migrating", "migration",
               "alter table", "create table", "drop table", "new table", "add table",
               "add column", "alter column", "drop column", "rename column",
               "create index", "drop index", "foreign key", "backfill"],
     "paths": ["**/migrations/**", "**/migration/**", "**/alembic/**", "*.sql",
               "**/schema.*", "*.schema.json"]},
    {"name": "data-deletion",
     "words": ["delete", "deleted", "deleting", "deletion", "purge", "purged", "purging", "wipe",
               "wiped", "wiping", "truncate", "truncated", "erase", "erased", "overwrite",
               "overwritten", "overwriting", "destroy", "destroyed", "hard delete",
               "remove data", "drop data", "retention", "rewrite history", "reset --hard"],
     "paths": []},
    {"name": "credentials",
     "words": ["credential", "secret", "password", "auth", "oauth", "authenticate",
               "authenticated", "authentication", "authorization", "api key", "access token", "auth token", "refresh token",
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
     "words": ["deploy", "deployed", "deploying", "deployment", "release", "released",
               "releasing", "publish", "published", "publishing", "ci", "continuous integration", "github actions",
               "rollout", "rollback", "dockerfile", "kubernetes", "terraform", "git push",
               "force push", "force pushed", "push to main", "merge to main",
               "version bump", "cron", "cron job"],
     "paths": [".github/**", ".gitlab-ci.yml", ".circleci/**", "Jenkinsfile",
               "azure-pipelines.yml", "Dockerfile", "docker-compose*.yml", "*.tf",
               "**/k8s/**", "**/helm/**", "Procfile", "fly.toml", "vercel.json",
               "netlify.toml"]},
    {"name": "dependencies",
     "words": ["new dependency", "add dependency", "upgrade dependency",
               "update dependency", "bump dependency", "bump version of",
               "pin version of", "pin dependency", "dependency upgrade", "add package",
               "new package", "third-party library", "third-party package",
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
word matches as the module docstring says (plurals, and up to two words
inside a phrase), so no plural and no article form is listed."""

INSTRUCTION_DOOR = "agent-settings"
INSTRUCTION_DOOR_WORDS = ("claude.md", "agents.md")
INSTRUCTION_DOOR_PATHS = ("CLAUDE.md", "AGENTS.md")
"""What the built-in door of that name says about the project's instruction
files. With stages.build.instructions "edit" a build may edit those files,
so `active` leaves these words and paths out of the built-in door: with
them, every item that names CLAUDE.md and every build that changed it would
be a one-way door, and each such pull request a person's. A path pattern
with no slash is a file name at any depth, so the two paths cover the files
of every folder."""

_ALNUM = r"[^\W_]"                  # a letter or a digit: what a word is made of
_JOIN = r"[\s\-_/]+"                # what may stand between the words of a phrase
_SPLIT = re.compile(r"[\s\-_/]+")
_FILLER = r"[ \t\-_/]+[^\W_]+"     # one filler word: no newline, no punctuation
_SAME_LINE = r"[ \t\-_/]+"
# Adjacent words, or one or two fillers: bounded, so the pattern stays linear.
_GLUE = "(?:" + _JOIN + "|(?:" + _FILLER + "){1,2}" + _SAME_LINE + ")"
_CONSONANT_Y = re.compile(r"[^\W\d_aeiou]y\Z", re.IGNORECASE)


def active(cfg: dict) -> list:
    """The doors in force: the defaults, each replaced by a config door of
    the same name, then the other config doors in their order. Copies.

    With stages.build.instructions "edit" the built-in agent-settings door
    comes without INSTRUCTION_DOOR_WORDS and INSTRUCTION_DOOR_PATHS; every
    other word and path of it stays. A config door named agent-settings is
    the operator's own list and is used exactly as written, whatever the
    mode, and so is every other config door. The mode is asked on every
    call and nothing is kept, so a changed config takes effect at once. A
    door already recorded on a triage record is not this function's: it
    stays until a re-groom or `factory clear-door`."""
    mine = list((cfg or {}).get("oneWayDoors") or [])
    named = {door.get("name"): door for door in mine if isinstance(door, dict)}
    found = [copy.deepcopy(named.get(door["name"], door)) for door in DEFAULT_DOORS]
    if store.instruction_mode(cfg) == "edit" and INSTRUCTION_DOOR not in named:
        for door in found:
            if door["name"] == INSTRUCTION_DOOR:
                door["words"] = [w for w in door["words"] if w not in INSTRUCTION_DOOR_WORDS]
                door["paths"] = [p for p in door["paths"] if p not in INSTRUCTION_DOOR_PATHS]
    defaults = {door["name"] for door in DEFAULT_DOORS}
    found.extend(copy.deepcopy(door) for door in mine
                 if isinstance(door, dict) and door.get("name") not in defaults)
    return found


def _word_re(word: str):
    """A whole-word pattern for `word`, or None for a blank one. Spaces,
    hyphens, underscores and slashes inside a phrase match any run of them,
    and up to two filler words may sit between two words of the phrase, on
    one line and with no punctuation. The last word may end in s or es
    ("access tokens"), or in ies when it ends in a consonant and y. Every
    part is escaped, so a word from a config is never a pattern."""
    parts = [p for p in _SPLIT.split(word.strip()) if p]
    if not parts:
        return None
    last = parts[-1]
    if _CONSONANT_Y.search(last):
        tail = re.escape(last[:-1]) + "(?:y(?:e?s)?|ies)"
    else:
        tail = re.escape(last) + "(?:e?s)?"
    body = _GLUE.join([re.escape(p) for p in parts[:-1]] + [tail])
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
    per segment, both folded as the disk folds a name (factory_store
    .fold_name: any case, any Unicode form, AGENTſ.md is AGENTS.md), with **
    for any number of folders. The path is normalised first, so
    src/../.github/x is .github/x. Never raises: a pattern fnmatch cannot
    read matches nothing."""
    pat = (_pattern_segments(store.fold_name(pattern))
           if isinstance(pattern, str) else None)
    parts = (_segments(posixpath.normpath(store.fold_name(path)))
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


def _door_words(door: dict):
    """(word, pattern) for each word of `door` that makes a pattern."""
    for word in door.get("words") or []:
        found = _word_re(word) if isinstance(word, str) else None
        if found is not None:
            yield word, found


def word_match(text: str, door_list: list):
    """{"name", "matched"} for the first door in `door_list` one of whose
    words is in `text`, else None. `matched` is 'word "<word>"'. Words only:
    a door's paths are not read. For a text that is not an item, such as a
    decision's own words."""
    text = text if isinstance(text, str) else ""
    for door in door_list:
        if not isinstance(door, dict):
            continue
        for word, found in _door_words(door):
            if found.search(text):
                return {"name": str(door.get("name")), "matched": f'word "{word.strip()}"'}
    return None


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
        for word, found in _door_words(door):
            for where, text in texts:
                if found.search(text):
                    return {"name": str(door.get("name")),
                            "matched": f'word "{word.strip()}" in the {where}'}
        for pattern in door.get("paths") or []:
            for path in paths:
                if path_matches(pattern, path):
                    return {"name": str(door.get("name")), "matched": f"path {path}"}
    return None
