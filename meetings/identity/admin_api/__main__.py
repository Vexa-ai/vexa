"""`python -m admin_api` and `uvicorn admin_api.__main__:app`: start the service."""
from vexa_identity import __main__ as service


def __getattr__(name: str):
    """`app` is made only when it is asked for, so an import opens no database."""
    return getattr(service, name)


if __name__ == "__main__":
    service.main()
