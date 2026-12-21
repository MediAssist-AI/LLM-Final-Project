"""Entry point for the Streamlit Community Cloud course demo."""

import sys
from pathlib import Path

# Streamlit adds the entrypoint directory to sys.path. The shared app lives above it.
ROOT = str(Path(__file__).resolve().parents[1])
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.frontend import main


if __name__ == "__main__":
    main(demo_only=True, upload_limit_mb=25)
