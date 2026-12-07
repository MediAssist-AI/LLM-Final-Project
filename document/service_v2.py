"""V2 PDF summary service foundation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import BinaryIO

from shared.contracts import ModelClient, SummaryResult

UploadSource = bytes | BinaryIO
