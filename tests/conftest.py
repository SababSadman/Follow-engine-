"""Every test runs offline: OpenCLI is faked and all files live in pytest's tmp_path."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
