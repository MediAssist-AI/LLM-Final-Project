"""Entry point for the Streamlit Community Cloud course demo."""

import sys
from pathlib import Path

# Streamlit adds the entrypoint directory to sys.path. The shared app lives above it.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.frontend import main


if __name__ == "__main__":
    main(demo_only=True, upload_limit_mb=25)
