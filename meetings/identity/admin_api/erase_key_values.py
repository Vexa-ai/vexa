"""`python -m admin_api.erase_key_values`: erase the stored values of API keys and sessions."""
import sys

from vexa_identity.erase_key_values import main

if __name__ == "__main__":
    sys.exit(main())
