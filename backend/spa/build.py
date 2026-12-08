"""Where the built frontend lives, and which of its files never change.

Kept free of Django imports so settings.py can use it.
"""

import re
from pathlib import Path

# Vite names every built JS and CSS file with an 8-character content hash
# (assets/index-CSMgiIuT.js). A changed file gets a new name, so these can be
# cached for a year. index.html and favicon.svg keep their names and are not.
HASHED_ASSET_URL = re.compile(r"^/assets/.+-[A-Za-z0-9_-]{8}\.[A-Za-z0-9]+$")


def is_hashed_asset(path: str, url: str) -> bool:
    """WhiteNoise's immutable-file test: ``url`` is the file's URL path."""
    return HASHED_ASSET_URL.match(url) is not None


def index_file(dist_dir: Path) -> Path:
    return dist_dir / "index.html"
