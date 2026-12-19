import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SUPPORTING_DIR = os.path.join(_PROJECT_ROOT, 'supporting files')

for _path in (_PROJECT_ROOT, _SUPPORTING_DIR):
    if _path not in sys.path:
        sys.path.insert(0, _path)
