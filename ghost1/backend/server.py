"""Process entrypoint for the Ghost 1.0 Flask API.

``python -m ghost1.backend.server`` builds a runtime from the process
environment, refuses to bind without a usable secret and API token, then
serves ``create_app(runtime)``.
"""

from __future__ import annotations

import os
import sys

from ghost1.api import create_app
from ghost1.config import ConfigError, validate_flask_runtime
from ghost1.runtime import build_runtime


def main() -> None:
    try:
        runtime = build_runtime(os.environ)
        validate_flask_runtime(runtime.config)
    except (ConfigError, ValueError) as exc:
        print(f"Ghost API refused to start: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc

    app = create_app(runtime)
    app.run(host=runtime.config.host, port=runtime.config.port, debug=runtime.config.debug)


if __name__ == "__main__":
    main()
