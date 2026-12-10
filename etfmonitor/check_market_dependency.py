"""Exit status only: avoid Windows PowerShell native -c quote stripping."""
import importlib.metadata
import sys

try:
    ready = importlib.metadata.version('eltdx') == '3.3.8'
except importlib.metadata.PackageNotFoundError:
    ready = False
sys.exit(0 if ready else 1)
