"""
Contract tests for skipping (core.check.CheckContext.skipped) across every
check in checks.ALL_CHECKS: each check leaves a skipped folder unread on its
own, without the run's safety net (core.run.run_checks drops findings from
skipped paths too).

Joshua Evans, 2026-12-06 (written with Claude Opus 5.5)
"""

import sys

import pytest

from birdwatcher.checks import ALL_CHECKS
from birdwatcher.core.check import CheckContext
from birdwatcher.core.web import LinkStatus

LIB = "docs/lib"
BAD_PAGE = """# Lib page

### Skipped a level

Teh link to [nowhere](#no-such-section), [a missing page](missing.md)
and [a gone site](https://example.invalid/gone).

![](picture.png)

We recieve the wrong spelling here.

Python
```python
x = 1
```
"""


def problem_course(root):
    """A course whose docs/lib folder gives every check something to report."""
    docs = root / "docs"
    lib = root / LIB / "Lab02-Stuff"
    lib.mkdir(parents=True)
    (docs / "_config.yml").write_text("title: Course\n", encoding="utf-8")
    (docs / "index.md").write_text("---\ntitle: Home\n---\n# Home\n", encoding="utf-8")
    (lib / "page.md").write_text(BAD_PAGE, encoding="utf-8")
    (lib / "Lab03-Instructions.md").write_text(BAD_PAGE, encoding="utf-8")
    (lib / "code.py").write_text("import os\n# we recieve nothing\n", encoding="utf-8")
    (lib / "code.js").write_text("// we recieve nothing\n", encoding="utf-8")
    return root


def every_link_is_gone(addresses, report_progress):
    return {address: LinkStatus(404) for address in addresses}


def found_in_lib(check, root, skipped):
    context = CheckContext(
        root, None, look_up_links=every_link_is_gone, skipped=skipped
    )
    return [f for f in check.run(context) if f.path.startswith(LIB)]


@pytest.mark.parametrize("check", ALL_CHECKS, ids=lambda check: check.id)
def test_every_check_finds_problems_in_the_folder_when_it_is_not_skipped(
    tmp_path, check
):
    assert found_in_lib(check, problem_course(tmp_path), ())


@pytest.mark.parametrize("check", ALL_CHECKS, ids=lambda check: check.id)
def test_no_check_reads_a_skipped_folder(tmp_path, check):
    assert found_in_lib(check, problem_course(tmp_path), (LIB,)) == []


@pytest.mark.parametrize("check", ALL_CHECKS, ids=lambda check: check.id)
def test_a_skipped_file_is_left_out_on_its_own(tmp_path, check):
    root = problem_course(tmp_path)
    skipped = (f"{LIB}/Lab02-Stuff/page.md", f"{LIB}/Lab02-Stuff/Lab03-Instructions.md")
    found = found_in_lib(check, root, skipped)
    assert not [f for f in found if f.path in skipped]


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
