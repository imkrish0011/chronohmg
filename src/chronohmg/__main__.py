"""Allow `python -m chronohmg <cmd>` invocation."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
