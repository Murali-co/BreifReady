"""Export FastAPI OpenAPI schema to shared/openapi.json for frontend type generation."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import create_app


def export_openapi(output_path: Path | None = None) -> Path:
    """Write the FastAPI OpenAPI JSON schema to disk."""
    app = create_app()
    schema = app.openapi()
    target = output_path or (Path(__file__).resolve().parents[2] / "shared" / "openapi.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8")
    return target


if __name__ == "__main__":
    written = export_openapi()
    print(f"Exported OpenAPI schema to {written}")
