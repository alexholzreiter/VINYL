import os
import sys
import tempfile
from pathlib import Path

# Keep tests away from the real settings file and make the project importable.
os.environ['VINYL_SETTINGS_FILE'] = str(Path(tempfile.mkdtemp()) / 'settings.json')
os.environ.pop('VINYL_RECOGNITION', None)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
