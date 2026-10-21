import os
from pathlib import Path


def load_dotenv(path: str | Path = Path(__file__).resolve().parent.parent / ".env") -> None:
    """Load KEY=VALUE lines into os.environ. Never prints or logs values."""
    path = Path(path)
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
