"""Progress bars for the download loops. Bars show only in an interactive terminal;
logs (sync_all.sh, launchd, pipes) keep one line per item."""
import sys

from tqdm import tqdm


def progress(total, desc, unit, **kwargs):
    """A bar on stderr, disabled unless both stdout and stderr are a terminal."""
    kwargs.setdefault('disable', not (sys.stdout.isatty() and sys.stderr.isatty()))
    return tqdm(total=total, desc=desc, unit=unit, dynamic_ncols=True, **kwargs)


def say(message):
    """print() that does not cut through an open bar."""
    tqdm.write(message)


def report(bar, line, ok=True):
    """Count one item. With a bar, only failures are printed; otherwise every line."""
    if bar.disable or not ok:
        say(line)
    bar.update(1)
