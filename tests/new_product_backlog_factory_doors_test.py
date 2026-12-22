"""factory_doors: the one-way-door check. Pure code, no run, no git."""
import copy
import os
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "skills" / "new-product-backlog" / "scripts"
sys.path.insert(0, str(SCRIPTS))

# A test process can never start the real claude: see factory_runner.NO_REAL_RUNS_ENV.
os.environ.setdefault("BACKLOG_FACTORY_NO_REAL_RUNS", "1")

import factory_doors as doors  # noqa: E402
import factory_stages as stages  # noqa: E402
import factory_store as store  # noqa: E402

NAMES = ["schema", "data-deletion", "credentials", "money", "public-interface", "deploy",
         "dependencies", "agent-settings"]


def item(name="Tidy the report", description="", notes=""):
    return {"id": "BL-001", "name": name, "description": description, "notes": notes}


def match(it, paths=(), door_list=None):
    return doors.match(it, list(paths), doors.DEFAULT_DOORS if door_list is None else door_list)


class DefaultsTest(unittest.TestCase):
    def test_the_eight_classes_in_order_each_with_words_and_paths(self):
        self.assertEqual([d["name"] for d in doors.DEFAULT_DOORS], NAMES)
        for door in doors.DEFAULT_DOORS:
            self.assertEqual(set(door), {"name", "words", "paths"})
            self.assertTrue(door["words"], door["name"])
            self.assertTrue(all(isinstance(w, str) and w.strip() for w in door["words"]))
            self.assertTrue(all(isinstance(p, str) and p.strip() for p in door["paths"]))

    def test_the_defaults_pass_the_config_validation(self):
        cfg = copy.deepcopy(store.DEFAULT_CONFIG)
        cfg["oneWayDoors"] = copy.deepcopy(doors.DEFAULT_DOORS)
        self.assertEqual(store.validate_config(cfg), [])

    def test_each_default_door_matches_its_item_and_not_its_near_miss(self):
        cases = {
            "schema": ("Migrate users to the new table", "Immigration form copy"),
            "data-deletion": ("Purge the old exports", "Add an undelete button"),
            "credentials": ("Rotate the API key", "Show a passwordless hint"),
            # "Stripes" is the plural of the word "stripe", so the near miss is "Striped".
            "money": ("Send the invoice by email", "Striped lines on the chart"),
            "public-interface": ("Add a CLI subcommand for exports", "Climate chart colours"),
            "deploy": ("Deploy the site on Fridays", "Redeployable widgets"),
            "dependencies": ("Add a new dependency on requests", "Show the dependency graph"),
            "agent-settings": ("Change the launchd job", "Hookups for the dashboard"),
        }
        self.assertEqual(sorted(cases), sorted(NAMES))
        for name, (hit, miss) in cases.items():
            with self.subTest(door=name):
                found = match(item(hit))
                self.assertIsNotNone(found, hit)
                self.assertEqual(found["name"], name)
                self.assertIsNone(match(item(miss)), miss)

    def test_each_door_with_paths_matches_a_likely_file(self):
        cases = {
            "schema": "db/migrations/0001_init.sql",
            "credentials": ".env",
            "deploy": ".github/workflows/ci.yml",
            "dependencies": "requirements.txt",
            "agent-settings": ".claude/settings.json",
        }
        for name, path in cases.items():
            with self.subTest(door=name):
                self.assertEqual(match(item(), [path]),
                                 {"name": name, "matched": f"path {path}"})
        self.assertIsNone(match(item(), ["src/report.py", "README.md"]))

    def test_the_plain_names_of_the_dangerous_things_are_caught(self):
        cases = {
            "schema": ["Move the sessions to a new database", "Add a column for the due date",
                       "Create table audit_log", "Drop table old_exports",
                       "Alter table users", "Add a new table for exports",
                       "Drop index users_by_email", "Create index on users"],
            "data-deletion": ["Overwrite the cache file", "Truncate the log table",
                              "Wipe the uploads folder", "Destroy the old sessions",
                              "Rewrite history on the branch", "Run git reset --hard"],
            "credentials": ["Add auth to the editor", "Sign in with OAuth",
                            "Rotate the API key", "Reset the password", "Store the secret",
                            "Send the bearer token", "Read the env var",
                            "Read an environment variable"],
            "deploy": ["git push the tags", "Force push the branch",
                       "Run the cleanup from cron", "Merge to main after review",
                       "A version bump for the site"],
            "dependencies": ["Upgrade the dependency on lxml", "Upgrade dependencies",
                             "Bump the version of lxml", "Pin the version of lxml",
                             "Update the dependencies", "Add a package for charts"],
        }
        for name, texts in cases.items():
            for text in texts:
                with self.subTest(door=name, text=text):
                    found = match(item(text))
                    self.assertIsNotNone(found, text)
                    self.assertEqual(found["name"], name, text)
        for path in ("package.json", "requirements.txt", "requirements-dev.txt"):
            with self.subTest(path=path):
                self.assertEqual(match(item(), [path])["name"], "dependencies")

    def test_ordinary_phrasings_of_a_schema_change_and_new_dependencies_are_caught(self):
        cases = {
            "schema": ["Drop the users table", "Alter the users table",
                       "Add a new column for the due date", "Create a table for audit logs",
                       "Drop the legacy column", "Rename the column to due_at",
                       "Add a column", "Create the index on users"],
            "dependencies": ["Add dependencies for charts", "Bump the dependencies",
                             "Pin the dependencies", "Use third-party libraries",
                             "Add a new dependency", "Upgrade the dependency on lxml",
                             "Add the new packages"],
            "data-deletion": ["Purged rows stay gone", "Remove the old data"],
            "credentials": ["Authenticate the caller", "Authenticated users only"],
        }
        for name, texts in cases.items():
            for text in texts:
                with self.subTest(door=name, text=text):
                    found = match(item(text))
                    self.assertIsNotNone(found, text)
                    self.assertEqual(found["name"], name, text)

    def test_the_new_words_still_need_whole_words(self):
        for text in ("Show the author", "Chronology view", "Secretary page",
                     "Databased cache", "Overwritable fields", "Pushpin icon",
                     "Upgraded dashboard", "Bumper sticker"):
            with self.subTest(text=text):
                self.assertIsNone(match(item(text)), text)


class WordsTest(unittest.TestCase):
    def test_migrate_the_verb_matches_and_immigration_does_not(self):
        self.assertEqual(match(item(description="We migrate users on Monday.")),
                         {"name": "schema", "matched": 'word "migrate" in the description'})
        self.assertIsNone(match(item(description="Immigration rules page.")))

    def test_where_it_matched_is_named(self):
        self.assertEqual(match(item(name="Write the migration"))["matched"],
                         'word "migration" in the name')
        self.assertEqual(match(item(notes="Needs a migration."))["matched"],
                         'word "migration" in the notes')

    def test_any_case_and_hyphenated_slashed_or_underscored_text(self):
        self.assertEqual(match(item(description="MIGRATION day"))["name"], "schema")
        self.assertEqual(match(item(description="the schema-migration step"))["name"], "schema")
        self.assertEqual(match(item(description="see auth/password reset"))["name"],
                         "credentials")
        self.assertEqual(match(item(description="read user_password"))["name"], "credentials")

    def test_a_phrase_matches_across_spaces_hyphens_and_slashes(self):
        for text in ("Add sign in", "Add sign-in", "Add Sign  In", "Add sign/in"):
            with self.subTest(text=text):
                found = match(item(description=text))
                self.assertEqual(found["name"], "credentials", text)
                self.assertEqual(found["matched"], 'word "sign in" in the description')
        self.assertIsNone(match(item(description="Add a signing step")))

    def test_a_plural_ending_on_the_last_word_matches(self):
        cases = [("Rotate the access tokens", "credentials", "access token"),
                 ("Rotate refresh tokens", "credentials", "refresh token"),
                 ("Store credit cards", "money", "credit card"),
                 ("Add two subcommands", "public-interface", "subcommand"),
                 ("Stop the force pushes", "deploy", "force push"),
                 ("Rename the foreign keys", "schema", "foreign key")]
        for text, name, word in cases:
            with self.subTest(text=text):
                self.assertEqual(match(item(text)),
                                 {"name": name, "matched": f'word "{word}" in the name'})

    def test_the_plural_rule_still_needs_whole_words_and_only_ends_the_last_word(self):
        door_list = [{"name": "d", "words": ["credit card", "token"], "paths": []}]
        for text in ("credit cards", "Credit-Cards", "tokens", "token"):
            with self.subTest(text=text):
                self.assertIsNotNone(match(item(text), door_list=door_list), text)
        for text in ("credits card", "credit cardinal", "tokenizer", "tokensmith",
                     "tokenss", "detokens"):
            with self.subTest(text=text):
                self.assertIsNone(match(item(text), door_list=door_list), text)
        self.assertIsNone(match(item(description="Immigrations rules page.")))

    def test_a_y_word_also_matches_with_ies(self):
        door_list = [{"name": "d", "words": ["dependency", "key"], "paths": []}]
        for text in ("dependencies", "Dependency", "keys"):
            with self.subTest(text=text):
                self.assertIsNotNone(match(item(text), door_list=door_list), text)
        # Only a consonant plus y: "keies" is not a plural of "key".
        for text in ("keies", "dependenciess", "dependenc"):
            with self.subTest(text=text):
                self.assertIsNone(match(item(text), door_list=door_list), text)

    def test_a_phrase_allows_up_to_two_filler_words_inside_one_sentence(self):
        door_list = [{"name": "d", "words": ["drop table"], "paths": []}]
        hits = ["drop table", "Drop the table", "drop the users table", "DROP  the-users-table",
                "drop the users tables, then more"]
        for text in hits:
            with self.subTest(text=text):
                self.assertEqual(match(item(text), door_list=door_list),
                                 {"name": "d", "matched": 'word "drop table" in the name'})
        misses = ["drop the old users table", "drop. table", "drop the users.\nTable",
                  "drop it;\ntable", "drop it; table", "dropping table",
                  "drop tablet", "drop the immigration tablet", "drop the\ntable"]
        for text in misses:
            with self.subTest(text=text):
                self.assertIsNone(match(item(text), door_list=door_list), text)

    def test_a_phrase_split_across_two_sentences_does_not_match(self):
        door_list = [{"name": "d", "words": ["add column"], "paths": []}]
        for text in ("We add. Column widths grow", "add it, then a column? no",
                     "add the thing: column", "add a new nice column"):
            with self.subTest(text=text):
                self.assertIsNone(match(item(text), door_list=door_list), text)
        self.assertIsNotNone(match(item("add the new column"), door_list=door_list))

    def test_config_words_are_escaped_and_never_slow_or_raising(self):
        door_list = [{"name": "d", "words": ["a+b (c", "[x", "*", "x{2,}", "\\", "e.g. $"],
                      "paths": []}]
        self.assertIsNone(match(item("aab c plain text"), door_list=door_list))
        self.assertIsNotNone(match(item("use a+b (c here"), door_list=door_list))
        self.assertIsNotNone(match(item("a [x b"), door_list=door_list))
        long_text = "drop " + "the " * 50000 + "table"
        door_list = [{"name": "d", "words": ["drop table", "add new column"], "paths": []}]
        self.assertIsNone(match(item(description=long_text), door_list=door_list))

    def test_the_factory_brief_block_is_not_searched(self):
        block = stages.brief_block({"acceptance": ["Run the migration."], "notInScope": [],
                                    "paths": [], "check": "Look.", "size": "small"},
                                   "2026-12-18")
        self.assertIsNone(match(item(description="Tidy it.\n\n" + block)))
        self.assertEqual(match(item(description="A migration.\n\n" + block))["name"], "schema")

    def test_missing_or_null_fields_are_empty_text(self):
        self.assertIsNone(match({"id": "BL-001", "name": "Tidy", "description": None}))


class PathsTest(unittest.TestCase):
    def door(self, *patterns):
        return [{"name": "x", "words": [], "paths": list(patterns)}]

    def hits(self, pattern, path):
        return match(item(), [path], self.door(pattern)) is not None

    def test_double_star_is_any_depth_including_none(self):
        self.assertTrue(self.hits("**/migrations/**", "migrations/0001.py"))
        self.assertTrue(self.hits("**/migrations/**", "app/db/migrations/0001.py"))
        self.assertTrue(self.hits("src/**/*.sql", "src/a.sql"))
        self.assertTrue(self.hits("src/**/*.sql", "src/a/b/c.sql"))
        self.assertFalse(self.hits("src/**/*.sql", "lib/a.sql"))

    def test_a_path_matches_in_any_unicode_form(self):
        # A disk that ignores the form (macOS's) opens café/x by either name.
        nfc, nfd = "caf\u00e9", "cafe\u0301"
        self.assertTrue(doors.path_matches(f"{nfc}/x.md", f"{nfd}/x.md"))
        self.assertTrue(doors.path_matches(f"{nfd}/**", f"{nfc}/a/b.md"))
        self.assertTrue(self.hits(f"**/{nfc}/*.sql", f"db/{nfd}/1.sql"))

    def test_a_path_matches_as_the_disk_folds_its_name(self):
        # Final review B, I-1: APFS folds a name by full Unicode case folding
        # (U+017F is s, U+FB06 is st, sharp s is ss), which lower() does not.
        for pattern, path in (("tests/**", "testſ/test_core.py"),
                              ("AGENTS.md", "AGENTſ.md"),
                              ("**/AGENTS.md", "sub/AGENTſ.md"),
                              (".gitattributes", ".gitattributeſ"),
                              (".husky/**", ".huſky/pre-commit"),
                              ("Jenkinsfile", "Jenkinſfile"),
                              ("Jenkinsfile", "Jenkinsﬁle"),
                              (".mcp.json", ".mcp.jſon"),
                              ("docs/**", "docſ/x"),
                              ("stuff/*", "ﬆuff/x"),
                              ("strasse/**", "straße/x")):
            with self.subTest(path=path):
                self.assertTrue(doors.path_matches(pattern, path))
        # A Greek final sigma folds as a sigma does, and so does a capital.
        self.assertTrue(doors.path_matches("οσ/**", "ος/a"))
        self.assertTrue(doors.path_matches("οσ/**", "ΟΣ/a"))
        self.assertFalse(doors.path_matches("tests/**", "tests_old/x.py"))

    def test_the_fold_is_nfd_then_casefold(self):
        self.assertEqual(store.fold_name("Café"), store.fold_name("café"))
        self.assertEqual(store.fold_name("ﬆuff"), "stuff")
        self.assertEqual(store.fold_name("Σς"), store.fold_name("σσ"))

    def test_one_accented_letter_is_one_character_for_a_pattern(self):
        # Re-review B-5: ended in NFD, an accented letter was two code points
        # and ? or a bracket took one. Written with escapes: both forms.
        for pattern, path in (("caf?.md", "caf\u00e9.md"), ("caf?.md", "cafe\u0301.md"),
                              ("[\u00e9]x.md", "\u00e9x.md"), ("[\u00e9]x.md", "e\u0301x.md"),
                              ("?x.md", "\u00c9x.md"), ("docs/caf[\u00e9\u00e8].md", "docs/CAF\u00c9.md")):
            with self.subTest(pattern=ascii(pattern), path=ascii(path)):
                self.assertTrue(doors.path_matches(pattern, path))
        self.assertFalse(doors.path_matches("caf?.md", "cafe.mdx"))
        self.assertEqual(store.fold_name("Cafe\u0301"), "caf\u00e9")

    def test_a_single_star_stays_inside_one_folder(self):
        self.assertTrue(self.hits("src/*.py", "src/a.py"))
        self.assertFalse(self.hits("src/*.py", "src/a/b.py"))

    def test_a_pattern_with_no_slash_is_a_file_name_at_any_depth(self):
        self.assertTrue(self.hits("gitsync.py", "gitsync.py"))
        self.assertTrue(self.hits("gitsync.py", "skills/new-product-backlog/scripts/gitsync.py"))
        self.assertFalse(self.hits("gitsync.py", "scripts/gitsync.pyc"))
        self.assertTrue(self.hits("*.pem", "keys/server.pem"))

    def test_a_pattern_ending_in_a_slash_is_everything_in_that_folder(self):
        self.assertTrue(self.hits(".claude-plugin/", ".claude-plugin/plugin.json"))
        self.assertFalse(self.hits(".claude-plugin/", "docs/.claude-plugin.md"))

    def test_a_slash_pattern_is_matched_from_the_root(self):
        self.assertTrue(self.hits(".github/workflows/*.yml", ".github/workflows/ci.yml"))
        self.assertFalse(self.hits(".github/workflows/*.yml", "x/.github/workflows/ci.yml"))

    def test_a_leading_dot_slash_on_a_path_is_ignored(self):
        self.assertTrue(self.hits(".github/**", "./.github/workflows/ci.yml"))

    def test_a_path_is_normalised_before_it_is_matched(self):
        self.assertTrue(self.hits(".github/**", "src/../.github/workflows/ci.yml"))
        self.assertTrue(self.hits(".github/workflows/*.yml", "a/b/../../.github/workflows/x.yml"))
        self.assertTrue(self.hits(".env", "./config/../.env"))
        self.assertEqual(match(item(), ["src/../.github/workflows/ci.yml"])["name"], "deploy")

    def test_paths_match_in_any_case(self):
        self.assertTrue(self.hits(".github/**", ".GitHub/workflows/ci.yml"))
        self.assertTrue(self.hits("Dockerfile", "deploy/dockerfile"))
        self.assertTrue(self.hits("*.sql", "db/INIT.SQL"))
        self.assertEqual(match(item(), ["Package.JSON"])["name"], "dependencies")

    def test_bad_patterns_and_blank_words_never_raise_and_never_match(self):
        door_list = [{"name": "bad", "words": ["", "   "],
                      "paths": ["", "  ", "[", "[z-a]", "[!]", "\\"]}]
        self.assertIsNone(match(item(name="anything at all"), ["src/a.py", "a/b"], door_list))
        # An unclosed bracket is a literal character to fnmatch, not an error.
        self.assertIsNotNone(match(item(), ["x/["], [{"name": "lit", "words": [],
                                                       "paths": ["x/["]}]))

    def test_many_double_stars_stay_fast(self):
        pattern = "/".join(["**"] * 40) + "/z"
        path = "/".join(["a"] * 60)
        self.assertFalse(self.hits(pattern, path))


class ListTest(unittest.TestCase):
    def test_active_is_the_defaults_when_the_config_names_none(self):
        self.assertEqual(doors.active(copy.deepcopy(store.DEFAULT_CONFIG)), doors.DEFAULT_DOORS)
        self.assertEqual(doors.active({}), doors.DEFAULT_DOORS)

    def test_a_config_door_replaces_its_namesake_in_place_and_others_are_added(self):
        cfg = copy.deepcopy(store.DEFAULT_CONFIG)
        mine = {"name": "money", "words": ["ledger"], "paths": []}
        extra = {"name": "plugin", "words": [], "paths": [".claude-plugin/"]}
        cfg["oneWayDoors"] = [extra, mine]
        found = doors.active(cfg)
        self.assertEqual([d["name"] for d in found], NAMES + ["plugin"])
        self.assertEqual(found[NAMES.index("money")], mine)
        self.assertEqual(found[-1], extra)
        self.assertIsNone(match(item("Send the invoice"), door_list=found))
        self.assertEqual(match(item("Fix the ledger"), door_list=found)["name"], "money")
        self.assertEqual(match(item(), [".claude-plugin/plugin.json"], found)["name"], "plugin")

    def test_active_returns_copies(self):
        found = doors.active({})
        found[0]["words"].append("zzz")
        self.assertNotIn("zzz", doors.DEFAULT_DOORS[0]["words"])

    def test_the_first_door_in_list_order_wins(self):
        door_list = [{"name": "first", "words": ["report"], "paths": []},
                     {"name": "second", "words": ["tidy"], "paths": ["src/**"]}]
        self.assertEqual(match(item("Tidy the report"), ["src/a.py"], door_list)["name"],
                         "first")
        self.assertEqual(match(item("Tidy"), ["src/a.py"], door_list),
                         {"name": "second", "matched": 'word "tidy" in the name'})

    def test_words_are_found_before_paths_within_a_door(self):
        door_list = [{"name": "d", "words": ["tidy"], "paths": ["src/**"]}]
        self.assertEqual(match(item("Tidy"), ["src/a.py"], door_list)["matched"],
                         'word "tidy" in the name')


if __name__ == "__main__":
    unittest.main()
