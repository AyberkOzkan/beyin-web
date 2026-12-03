# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
import os
import tempfile
from pathlib import Path

# Windows may hand out an 8.3 short TEMP path (a RUNNER~1 user folder) while the app
# resolves vault paths to their long form; tests then compare two spellings of one folder.
_TEMP = str(Path(tempfile.gettempdir()).resolve())
tempfile.tempdir = _TEMP
os.environ["TEMP"] = os.environ["TMP"] = _TEMP
