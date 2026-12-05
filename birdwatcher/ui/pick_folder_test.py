"""
Contract tests for birdwatcher.ui.pick_folder and
system.choose_folder_in_process, with the picker and the process faked.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import io
import subprocess
import sys
from pathlib import Path

import pytest

from birdwatcher.ui.pick_folder import main
from birdwatcher.ui.system import PICKER_FAILED, choose_folder_in_process


def picked(argv, choose):
    out, err = io.StringIO(), io.StringIO()
    status = main(argv, choose=choose, out=out, err=err)
    return status, out.getvalue(), err.getvalue()


def test_the_chosen_folder_is_printed(tmp_path):
    starts = []

    def choose(start):
        starts.append(start)
        return tmp_path

    status, out, _ = picked([str(tmp_path / "start")], choose)
    assert status == 0
    assert out.strip() == str(tmp_path)
    assert starts == [tmp_path / "start"]


def test_a_cancelled_picker_prints_nothing():
    status, out, _ = picked([], lambda start: None)
    assert (status, out) == (0, "")


def test_no_picker_is_explained_with_its_own_status():
    def choose(start):
        raise OSError("no desktop session")

    status, out, err = picked([], choose)
    assert status == PICKER_FAILED
    assert out == ""
    assert "no desktop session" in err


class FakeRun:
    """Stands in for subprocess.run: records the command and answers with
    `status`, `out` and `err` (or raises `failure`)."""

    def __init__(self, status=0, out="", err="", failure=None):
        self.answer = (status, out, err)
        self.failure = failure
        self.commands = []

    def __call__(self, command, **kwargs):
        self.commands.append(command)
        if self.failure is not None:
            raise self.failure
        status, out, err = self.answer
        return subprocess.CompletedProcess(command, status, out, err)


def test_the_picker_runs_in_its_own_python_process(tmp_path):
    run = FakeRun(out=f"{tmp_path}\n")
    assert choose_folder_in_process(tmp_path / "start", run=run) == tmp_path
    [command] = run.commands
    assert command[0] == sys.executable
    assert command[1:3] == ["-m", "birdwatcher.ui.pick_folder"]
    assert command[3:] == [str(tmp_path / "start")]


def test_a_cancelled_picker_in_its_process_is_none():
    assert choose_folder_in_process(None, run=FakeRun(out="")) is None


@pytest.mark.parametrize(
    "run",
    [
        FakeRun(status=PICKER_FAILED, err="no desktop session"),
        FakeRun(failure=FileNotFoundError("python is gone")),
    ],
    ids=["no-picker", "no-process"],
)
def test_a_picker_process_that_fails_says_why(run):
    with pytest.raises(OSError, match="desktop session|python is gone"):
        choose_folder_in_process(Path("start"), run=run)


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
