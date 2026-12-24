"""`python -m admin_api.upgrade_from_0_10`: take a 0.10 database to this release's schema."""
import sys

from vexa_identity.upgrade_from_0_10 import main

if __name__ == "__main__":
    sys.exit(main())
