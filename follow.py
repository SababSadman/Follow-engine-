"""Follow Engine command line: run `python follow.py --help` with the project's virtual environment."""
import sys

from follow.cli import main

if __name__ == "__main__":
    sys.exit(main())
