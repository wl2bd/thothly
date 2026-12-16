"""Typeset one Typst file to PDF. Run by pdf.py as its own process.

The compiler is native code working on text from the open web: apart, it can be
stopped when it runs long, and a crash in it is an exit code instead of the end
of the server.
"""

import sys
from pathlib import Path


def main(source: str, output: str, fonts: str) -> None:
    import typst

    typst.compile(source, output=output, root=str(Path(source).parent), font_paths=[fonts])


if __name__ == "__main__":
    main(*sys.argv[1:4])
