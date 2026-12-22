import datetime
import tempfile
import unittest
from pathlib import Path

from check_deps import policy_problems, scan_problems
from check_vendor import problems

TODAY = datetime.date(2027, 1, 10)
COMMIT = "a" * 40
SOURCE = (
    f"License: MIT\nSource: https://example.com/x\nCommit: `{COMMIT}`\n\n## Files\n- `LICENSE`\n"
)


def scan(license="MIT", denied=(), severity=None):
    item = {
        "package": {"name": "thing", "version": "1.0", "ecosystem": "PyPI"},
        "licenses": [license],
        "license_violations": list(denied),
    }
    if severity is not None:
        item["groups"] = [{"ids": ["GHSA-x"], "max_severity": severity}]
    return {"results": [{"packages": [item]}]}


def check(result, *exceptions, local=frozenset()):
    policy = {"fail_severity": 7.0, "exception": list(exceptions)}
    return scan_problems(result, policy, set(local), TODAY)


def exception(id, until=TODAY):
    return {"id": id, "reason": "why", "until": until}


class Dependencies(unittest.TestCase):
    def test_denied_license_names_the_package(self):
        found = check(scan("GPL-3.0", ["GPL-3.0"]))
        self.assertEqual(found, ["thing@1.0: license GPL-3.0 is not allowed"])

    def test_lgpl_says_the_owner_decides(self):
        self.assertIn("owner's decision", check(scan("LGPL-3.0", ["LGPL-3.0"]))[0])

    def test_high_hole_names_the_advisory_and_a_lower_one_passes(self):
        self.assertIn("GHSA-x", check(scan(severity="7.0"))[0])
        self.assertEqual(check(scan(severity="6.9")), [])

    def test_unscored_advisory_fails(self):
        self.assertIn("unknown", check(scan(severity=""))[0])

    def test_exception_excuses_until_its_end_date(self):
        yesterday = TODAY - datetime.timedelta(days=1)
        self.assertEqual(check(scan(severity="9.8"), exception("GHSA-x")), [])
        self.assertTrue(check(scan(severity="9.8"), exception("GHSA-x", yesterday)))
        self.assertTrue(policy_problems({"exception": [exception("GHSA-x", yesterday)]}, TODAY))

    def test_exception_needs_all_fields(self):
        self.assertEqual(len(policy_problems({"exception": [{}]}, TODAY)), 2)

    def test_only_our_own_packages_may_have_no_license(self):
        unknown = scan("UNKNOWN", ["UNKNOWN"])
        self.assertTrue(check(unknown))
        self.assertEqual(check(unknown, local={"thing"}), [])


class Vendor(unittest.TestCase):
    def found(self, **files):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root, "project")
            folder.mkdir()
            for name, text in files.items():
                (folder / name.replace("_", ".")).write_text(text)
            return problems(Path(root))

    def test_good_folder(self):
        self.assertEqual(self.found(LICENSE="MIT", SOURCE_md=SOURCE), [])

    def test_missing_license(self):
        self.assertIn("no LICENSE file", self.found(SOURCE_md=SOURCE)[0])

    def test_missing_commit(self):
        found = self.found(LICENSE="MIT", SOURCE_md=SOURCE.replace(COMMIT, ""))
        self.assertEqual(found, ["vendor/project/SOURCE.md has no valid Commit: line"])

    def test_listed_file_must_exist(self):
        found = self.found(LICENSE="MIT", SOURCE_md=SOURCE + "- `gone.py`\n")
        self.assertIn("gone.py", found[0])


if __name__ == "__main__":
    unittest.main()
