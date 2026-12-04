"""Export deterministic OpenAPI JSON contract for frontend SDK generation."""

import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "src"))

from mtc.main import app


def main() -> None:
    out_path = (
        Path(sys.argv[1])
        if len(sys.argv) > 1
        else BACKEND.parent / "docs" / "openapi.json"
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    spec = app.openapi()
    out_path.write_text(
        json.dumps(spec, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"Exported OpenAPI spec ({len(spec.get('paths', {}))} paths) -> {out_path}")


if __name__ == "__main__":
    main()
