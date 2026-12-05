"""Unit checks for reading the guideline (rule-based). Run:  python tests/test_analysis.py   (or: pytest tests)"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.llm import group_size_range  # noqa: E402


def test_group_size_range():
    cases = {"- Work in a group of (4-5) members.": (4, 5),
             "Form yourselves into groups of 5 students.": (5, 5),
             "Teams of four or five.": (4, 5),
             "groups of 4 to 5 people": (4, 5),
             "Students work in groups of up to 6.": (6, 6),
             "3-4 members per group": (3, 4),
             "(4–5) students in each group": (4, 5),
             "a maximum of 5 members": (5, 5),
             "This is an individual assignment.": (0, 0),
             "Group 1 presents first.": (0, 0)}
    for text, want in cases.items():
        assert group_size_range(text) == want, (text, group_size_range(text))


if __name__ == "__main__":
    test_group_size_range()
    print("PASS test_group_size_range")
