"""Unit checks for the Turnitin checkpoint rules. Run:  python tests/test_turnitin.py   (or: pytest tests)"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.turnitin import _EACH_SUBMITS, checkpoint_applies, target_from_text  # noqa: E402


def test_each_member_submits_verb_forms():
    yes = ["Each member submits their own section",
           "Each student writes his/her own chapter",
           "Each member must submit their own section in the report",
           "Each group member produces his or her own part",
           "Each student completes their individual component",
           "Each member should write an individual section"]
    no = ["Each member must attend the presentation",
          "The group submits one report",
          "Each member writes code"]
    for t in yes:
        assert _EACH_SUBMITS.search(t), t
    for t in no:
        assert not _EACH_SUBMITS.search(t), t


def test_checkpoint_only_for_written_work():
    assert not checkpoint_applies("Statistics mid-term revision", "", "Exam / test revision")
    assert not checkpoint_applies("Final exam revision", "Revise chapters 1-6 for the exam.", "General assignment")
    assert not checkpoint_applies("Quiz 2 preparation", "", "General assignment")
    assert checkpoint_applies("Software test plan report", "", "Written report / essay")
    assert not checkpoint_applies("Cloud computing presentation", "A 10 minute talk in class.", "Presentation")
    assert checkpoint_applies("Cloud computing presentation", "Upload your slides to Moodle.", "Presentation")
    assert checkpoint_applies("Cloud computing presentation", "Submit a short report with the slides.", "Presentation")
    assert checkpoint_applies("Data Mining individual report", "", "Written report / essay")


def test_target_from_text():
    assert target_from_text("Turnitin similarity must be below 15%.") == 15
    assert target_from_text("The similarity index should not exceed 20%") == 20
    assert target_from_text("Write an essay.") is None


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("PASS", name)
