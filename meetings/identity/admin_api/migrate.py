"""`python -m admin_api.migrate`: bring the tables up to date once, then exit."""
import sys

from vexa_identity.migrate import main

if __name__ == "__main__":
    sys.exit(main())
