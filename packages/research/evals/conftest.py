import sys
from pathlib import Path

# The stand-in tools are the ones that the tests use.
sys.path.insert(0, str(Path(__file__).parent.parent / "tests"))
