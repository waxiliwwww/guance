"""One private root for assistant state, independent of model/channel."""
import os
from pathlib import Path
from instance import discover
REPO = Path(__file__).resolve().parent.parent
INSTANCE=discover()
DATA = Path(os.environ.get('PERSONAL_AGENT_DATA_DIR',os.environ.get('GUANCE_ASSISTANT_DATA_DIR',INSTANCE['data_root'] if INSTANCE else REPO / 'data' / 'assistant'))).resolve()
WORKSPACE = DATA / 'workspace'
