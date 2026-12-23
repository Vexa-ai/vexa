"""`python -m admin_api.prune_expired_keys`: delete API keys that have expired."""
import sys

from vexa_identity.prune_expired_keys import main

if __name__ == "__main__":
    sys.exit(main())
