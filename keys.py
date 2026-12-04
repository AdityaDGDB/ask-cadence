"""Find the Gemini API key in a local .env file (git-ignored)."""
import re
from pathlib import Path

# Accepts NAME=value, NAME="value", export NAME=value and $env:NAME = "value".
PATTERN = re.compile(
    r"""^\s*(?:export\s+|set\s+|\$env:)?(?:GEMINI|GOOGLE)_API_KEY\s*[=:]\s*["']?([^\s"';]+)""",
    re.MULTILINE | re.IGNORECASE,
)


def key_from_env_file(path: Path = Path(__file__).parent / ".env") -> str | None:
    if not path.is_file():
        return None
    match = PATTERN.search(path.read_text(encoding="utf-8-sig"))
    return match.group(1) if match else None
