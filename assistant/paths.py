"""One private root for assistant state, independent of model/channel."""
import os
from pathlib import Path
REPO = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get('GUANCE_ASSISTANT_DATA_DIR', REPO / 'data' / 'assistant')).resolve()
WORKSPACE = DATA / 'workspace'
