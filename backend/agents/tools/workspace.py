"""Default filesystem-tool workspace, separate from shared temporary storage."""

import os
from pathlib import Path


def default_workspace() -> Path:
    """Create the configured workspace with owner-only permissions by default."""
    configured = os.environ.get("NESTED_TOOL_WORKSPACE")
    path = Path(configured).expanduser() if configured else Path.home() / ".nested-ai" / "workspace"
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path.resolve()
