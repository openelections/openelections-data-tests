import csv
import os
import subprocess
import sys
import tempfile
import unittest

from data_tests.split_districts import SplitDistricts

HEADERS = ["county", "precinct", "office", "district", "party", "candidate", "votes"]


def run(rows, headers=None, is_primary=False):
    headers = HEADERS if headers is None else headers
    data_test = SplitDistricts(headers, is_primary=is_primary)
    data_test.test(headers)
    for row in rows:
        data_test.test(row)
    return data_test


class SplitDistrictsTest(unittest.TestCase):
    # Districts 10 and 101 of the 2018 Oklahoma general election, with 101 truncated to 10.
    merged_rows = [
        ["Osage", "1", "State House", "10", "REP", "Judd Strom", "5"],
        ["Osage", "1", "State House", "10", "DEM", "Kevin Stacy", "4"],
        ["Oklahoma", "2", "State House", "10", "REP", "Robert Manger", "3"],
        ["Oklahoma", "2", "State House", "10", "DEM", "John Carpenter", "2"],
    ]

    def test_merged_contests(self):
        data_test = run(self.merged_rows)
        self.assertFalse(data_test.passed)

        failure_message = data_test.get_failure_message()
        self.assertRegex(failure_message, "1 State House contest")
        self.assertRegex(failure_message, "District 10:")
        self.assertRegex(failure_message, r"Row 2: Judd Strom, Kevin Stacy \(Osage\)")
        self.assertRegex(failure_message, r"Row 4: John Carpenter, Robert Manger \(Oklahoma\)")

    def test_merged_contests_without_precincts(self):
        headers = ["county", "office", "district", "party", "candidate", "votes"]
        rows = [[x for i, x in enumerate(row) if i != 1] for row in self.merged_rows]
        self.assertFalse(run(rows, headers).passed)

    def test_distinct_districts(self):
        rows = [list(row) for row in self.merged_rows]
        rows[2][3] = rows[3][3] = "101"
        self.assertTrue(run(rows).passed)

    def test_leading_zeros_are_the_same_district(self):
        rows = [list(row) for row in self.merged_rows]
        rows[2][3] = rows[3][3] = "010"
        self.assertFalse(run(rows).passed)

    def test_candidates_linked_through_other_precincts(self):
        rows = [
            ["a", "1", "State House", "1", "", "Ann Smith", "1"],
            ["a", "2", "State House", "1", "", "Bob Jones", "1"],
            ["a", "3", "State House", "1", "", "Ann Smith", "1"],
            ["a", "3", "State House", "1", "", "Bob Jones", "1"],
        ]
        self.assertTrue(run(rows).passed)

    def test_name_variants(self):
        for first, second in [("Ken King", "KEN KING"), ("Greg Smith", "SMITH, GREG"),
                              ("Poncho Nevárez", "P. Nevarez"), ("Joey Cardenas III", "Joey Cardenas Ill"),
                              ("Gary VanDeaver", "Gary Van Deaver"), ("Jay West", "REP Jay West"),
                              ("Tracy O. King(I)", "Tracy O. King"), ("Gaylan Wright Sr.", "Gaylan Wright"),
                              ("Howard Samuelson", "Howard Samelson"), ("Al Wu", "AL WU")]:
            with self.subTest(first=first, second=second):
                rows = [["a", "1", "State House", "1", "", first, "1"],
                        ["b", "2", "State House", "1", "", second, "1"]]
                self.assertTrue(run(rows).passed)

    def test_shared_first_name_is_not_a_variant(self):
        rows = [["a", "1", "State House", "1", "", "John Carpenter", "1"],
                ["b", "2", "State House", "1", "", "John Padora", "1"]]
        self.assertFalse(run(rows).passed)

    def test_placeholders_are_ignored(self):
        for name in ["Write-ins", "Write-In", "Over Votes", "UNDERVOTES", "Total", "No Candidate Filed", "YES", "NO",
                     "Not Assigned", "Ballots Cast", "Misc.", "Scattering", "Suppressed", ""]:
            with self.subTest(name=name):
                rows = [["a", "1", "State House", "1", "", "Ann Smith", "1"],
                        ["b", "2", "State House", "1", "", name, "1"]]
                self.assertTrue(run(rows).passed)

    def test_placeholders_do_not_link_contests(self):
        rows = self.merged_rows + [["Osage", "1", "State House", "10", "", "Write-ins", "1"],
                                   ["Oklahoma", "2", "State House", "10", "", "Write-ins", "1"]]
        self.assertFalse(run(rows).passed)

    def test_names_resembling_placeholders_are_kept(self):
        rows = [["a", "1", "State House", "1", "", "Ann Smith", "1"],
                ["b", "2", "State House", "1", "", "Mary Castle", "1"]]
        self.assertFalse(run(rows).passed)

    def test_primary_parties_are_separate_contests(self):
        rows = [["a", "1", "State House", "1", "DEM", "Ann Smith", "1"],
                ["b", "2", "State House", "1", "REP", "Bob Jones", "1"]]
        self.assertTrue(run(rows, is_primary=True).passed)
        self.assertFalse(run(rows, is_primary=False).passed)

        rows[1][4] = "DEM"
        data_test = run(rows, is_primary=True)
        self.assertFalse(data_test.passed)
        self.assertRegex(data_test.get_failure_message(), r"District 1 \(DEM\):")

    def test_other_offices_are_ignored(self):
        for office in ["U.S. House", "State Senate", "President"]:
            with self.subTest(office=office):
                rows = [row[:2] + [office] + row[3:] for row in self.merged_rows]
                self.assertTrue(run(rows).passed)

    def test_blank_districts_and_ragged_rows_are_ignored(self):
        rows = [row[:3] + [""] + row[4:] for row in self.merged_rows]
        rows.append(["Osage", "1", "State House", "10"])
        self.assertTrue(run(rows).passed)

    def test_placeholder_districts_are_ignored(self):
        self.assertTrue(run([row[:3] + ["NA"] + row[4:] for row in self.merged_rows]).passed)

    def test_extra_columns(self):
        self.assertFalse(run([row + [""] for row in self.merged_rows]).passed)
        self.assertTrue(run([row + ["x"] for row in self.merged_rows]).passed)

    def test_missing_headers(self):
        self.assertTrue(run([["a", "b"]], ["county", "votes"]).passed)

    def test_max_examples(self):
        rows = self.merged_rows + [row[:3] + ["20"] + row[4:] for row in self.merged_rows]
        data_test = run(rows)
        self.assertRegex(data_test.get_failure_message(), "2 State House contests")
        self.assertRegex(data_test.get_failure_message(), "District 20:")
        self.assertNotIn("Truncated", data_test.get_failure_message())

        truncated = data_test.get_failure_message(max_examples=1)
        self.assertRegex(truncated, "District 10:")
        self.assertNotRegex(truncated, "District 20:")
        self.assertRegex(truncated, r"\[Truncated to 1 examples\]")

    def test_command_line(self):
        script = os.path.join(os.path.dirname(__file__), os.pardir, "run_tests.py")
        fixed_rows = [list(row) for row in self.merged_rows]
        fixed_rows[2][3] = fixed_rows[3][3] = "101"
        for rows, return_code in [(self.merged_rows, 1), (fixed_rows, 0)]:
            with self.subTest(return_code=return_code), tempfile.TemporaryDirectory() as root:
                os.mkdir(os.path.join(root, "2018"))
                with open(os.path.join(root, "2018", "20181106__ok__general__precinct.csv"), "w", newline="") as f:
                    csv.writer(f).writerows([HEADERS] + rows)
                result = subprocess.run([sys.executable, script, "split_districts", root], capture_output=True,
                                        text=True)
                self.assertEqual(return_code, result.returncode, result.stderr)


if __name__ == "__main__":
    unittest.main()
