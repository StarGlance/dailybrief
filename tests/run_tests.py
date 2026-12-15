from __future__ import annotations
import sys
import unittest
from pathlib import Path
sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
def main(argv=None) -> int:
    args = list(argv or [])
    pattern = args[0] if args else 'test_*.py'
    suite = unittest.TestLoader().discover(str(HERE), pattern=pattern)
    result = unittest.TextTestRunner(verbosity=2, stream=sys.stdout).run(suite)
    return 0 if result.wasSuccessful() else 1
if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
