"""
Show the system's folder picker and print the chosen folder: run as
`python -m birdwatcher.ui.pick_folder [START]` by
system.choose_folder_in_process, so the picker has a main thread of its own.

Prints the chosen folder's path (nothing when cancelled) and exits 0; when no
picker can be shown, prints why to standard error and exits
system.PICKER_FAILED.

Joshua Evans, 2026-12-05 (written with Claude Opus 5.5)
"""

import sys
from pathlib import Path

from birdwatcher.ui.system import PICKER_FAILED, choose_folder_dialog


def main(argv=None, choose=choose_folder_dialog, out=None, err=None):
    """
    Show the picker and print the outcome.

    Args:
        argv (list[str] | None): The folder to start in, if any; None means
            sys.argv[1:].
        choose (Callable[[Path | None], Path | None]): The folder picker.
        out (TextIO | None): Where the chosen path goes; None means stdout.
        err (TextIO | None): Where a failure goes; None means stderr.

    Returns:
        int: 0, or PICKER_FAILED when no picker could be shown.
    """
    argv = sys.argv[1:] if argv is None else argv
    out = out or sys.stdout
    err = err or sys.stderr
    start = Path(argv[0]) if argv else None
    try:
        chosen = choose(start)
    except OSError as error:
        print(error, file=err)
        return PICKER_FAILED
    if chosen is not None:
        print(chosen, file=out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
