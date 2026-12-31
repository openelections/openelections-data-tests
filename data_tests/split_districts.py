import re
import unicodedata
from collections import defaultdict
from difflib import SequenceMatcher


class SplitDistricts:
    """Detects State House districts that appear to contain more than one contest.

    Candidates in the same contest should appear together in at least some of the same precincts (or counties, if the
    file doesn't have precincts).  If the candidates in a district form groups that never appear together, then it's
    likely that separate contests were given the same district, e.g., districts 100 and 101 were truncated to 10.
    """
    _office_regex = re.compile(r"(state (house|representative|assembly)|general assembly|assembly"
                               r"|house of delegates)\b", re.IGNORECASE)
    # Entries in the candidate column that don't identify a candidate.
    _placeholder_regex = re.compile(r"\bwrite[\s-]*ins?\b|\b(over|under)[\s-]*votes?\b|\b(over|under)\s*/|\btotals?\b"
                                    r"|\bballots?\b|\b(votes|times) cast\b|\bregistered voters\b|\bscatter"
                                    r"|\bno (candidate|vote)|\bnot assigned\b|^(blank|void)"
                                    r"|^(yes|no|misc\.?|miscellaneous|others?|rejected|invalid|cast|suppressed)$|^\W*$",
                                    re.IGNORECASE)
    _ignored_name_parts = {"jr", "sr", "ii", "iii", "ill", "iv", "dem", "rep", "lib", "ind", "grn"}
    _similarity_threshold = 0.8

    def __init__(self, headers: list[str], is_primary: bool = False):
        self._headers = headers
        self._is_primary = is_primary
        self._current_row = 0
        # Maps each (district, party) to a map of locations, each of which maps candidates to their first row.
        self._contests = defaultdict(lambda: defaultdict(dict))
        self._failures = None

        lowercase_headers = [x.strip().lower() for x in headers]
        self._indices = {x: lowercase_headers.index(x) for x in
                         ("county", "precinct", "office", "district", "party", "candidate") if x in lowercase_headers}
        self._has_required_headers = {"county", "office", "district", "candidate"}.issubset(self._indices)

    @property
    def passed(self) -> bool:
        return len(self._get_failures()) == 0

    def get_failure_message(self, max_examples: int = -1) -> str:
        failures = self._get_failures()
        contests = "contest" if len(failures) == 1 else "contests"
        message = f"There are {len(failures)} State House {contests} with groups of candidates that never appear in " \
                  f"the same location.  Separate contests may have been given the same district:\n"

        for count, ((district, party), groups) in enumerate(failures.items()):
            if (max_examples >= 0) and (count >= max_examples):
                message += f"\n\t[Truncated to {max_examples} examples]"
                return message

            message += f"\n\tDistrict {district}{f' ({party})' if party else ''}:"
            for row_number, candidates, counties in groups:
                message += f"\n\t\tRow {row_number}: {', '.join(candidates)} ({', '.join(counties)})"

        return message

    def test(self, row: list[str]):
        self._current_row += 1
        if not self._has_required_headers or len(row) < len(self._headers):
            return

        # Extra columns are only harmless if they're trailing and empty.  Otherwise, the row may be misaligned.
        if any(x.strip() for x in row[len(self._headers):]):
            return

        district = self._get_value(row, "district").lstrip("0")
        candidate = self._get_value(row, "candidate")
        # Skip districts that are blank or placeholders, e.g., "NA".
        if (not any(x.isdigit() for x in district) or not self._office_regex.match(self._get_value(row, "office"))
                or self._placeholder_regex.search(candidate)):
            return

        # Each party has its own contest in a primary.
        party = self._get_value(row, "party") if self._is_primary else ""
        location = (self._get_value(row, "county"), self._get_value(row, "precinct"))
        self._contests[(district, party)][location].setdefault(candidate, self._current_row)
        self._failures = None

    def _get_value(self, row: list[str], header: str) -> str:
        return row[self._indices[header]].strip() if header in self._indices else ""

    def _get_failures(self) -> dict:
        if self._failures is None:
            self._failures = {}
            for contest, locations in self._contests.items():
                groups = self._merge((set(x) for x in locations.values()), lambda x, y: not x.isdisjoint(y))
                if len(groups) > 1:
                    # The same candidate may be spelled differently in different locations.
                    groups = self._merge(groups, self._share_similar_name)
                if len(groups) > 1:
                    self._failures[contest] = sorted(self._describe(x, locations) for x in groups)

        return self._failures

    @staticmethod
    def _describe(group: set[str], locations: dict) -> tuple[int, list[str], list[str]]:
        """Returns the first row, the candidates, and the counties of the group."""
        row_number = min(row for x in locations.values() for candidate, row in x.items() if candidate in group)
        counties = {county for (county, _), x in locations.items() if not group.isdisjoint(x)}
        return row_number, sorted(group), sorted(counties)

    @staticmethod
    def _merge(groups, are_related) -> list[set[str]]:
        """Combines the groups that are directly or indirectly related."""
        merged = []
        for group in groups:
            unrelated = []
            combined = set(group)
            for other in merged:
                if are_related(other, group):
                    combined |= other
                else:
                    unrelated.append(other)
            merged = unrelated + [combined]

        return merged

    @staticmethod
    def _share_similar_name(group_1: set[str], group_2: set[str]) -> bool:
        return any(SplitDistricts._is_similar_name(x, y) for x in group_1 for y in group_2)

    @staticmethod
    def _is_similar_name(name_1: str, name_2: str) -> bool:
        parts_1, surname_1 = SplitDistricts._parse_name(name_1)
        parts_2, surname_2 = SplitDistricts._parse_name(name_2)
        if parts_1 == parts_2:
            return True

        # Only surnames are compared, since unrelated candidates often share a first name.
        shorter, longer = sorted((surname_1, surname_2), key=len)
        if len(shorter) >= 4 and (longer.startswith(shorter) or longer.endswith(shorter)):
            return True
        return SequenceMatcher(None, shorter, longer).ratio() >= SplitDistricts._similarity_threshold

    @staticmethod
    def _parse_name(name: str) -> tuple[set[str], str]:
        """Returns the normalized parts of the name, and the surname."""
        def get_parts(value: str) -> list[str]:
            parts = [x for x in re.split(r"[^a-z]+", value) if x and x not in SplitDistricts._ignored_name_parts]
            return [x for x in parts if len(x) > 1] or parts

        name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
        name = re.sub(r"\(.*?\)|['.]", "", name)
        parts = get_parts(name)
        # Names may be written as "surname, first name".
        before_comma, _, after_comma = name.partition(",")
        surname_parts = (get_parts(before_comma) if get_parts(after_comma) else None) or parts
        return set(parts), surname_parts[-1] if surname_parts else ""
