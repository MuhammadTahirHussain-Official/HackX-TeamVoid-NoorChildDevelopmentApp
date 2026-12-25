"""Write the OpenAPI document to a file: python -m nour.export_openapi docs/api/openapi.json"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from nour.config import Settings
from nour.main import create_app


def main(path: str) -> None:
    app = create_app(Settings(app_env="ci", _env_file=None))
    Path(path).write_text(json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {path}")


if __name__ == "__main__":
    main(sys.argv[1])
