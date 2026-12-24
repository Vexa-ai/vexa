"""shared/stand/fixtures/dev-stand/people.py · DEV STAND ONLY: the three dev-stand people seed.py creates (Ana, Ben, Cy), at their stable
stand-in-identity ids. Moved out of core/api/seedkeys.py: nothing in the running core reads them."""
import uuid


def dev_people():
    return [{"name": n, "id": str(uuid.uuid5(uuid.NAMESPACE_URL, "brain-dev/" + n))} for n in ("Ana", "Ben", "Cy")]
