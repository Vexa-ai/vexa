"""shared/stand/fixtures/dev-stand/people.py · DEV STAND ONLY: the three dev-stand people seed.py creates (Ana, Ben, Cy), at their stable
stand-in-identity ids, and the stand's broker, whose id is made the same way. Moved out of core/api/records/keys.py: nothing in the running core reads them."""
import uuid

STAND_BROKER = str(uuid.uuid5(uuid.NAMESPACE_URL, "brain-dev/broker"))   # the broker of a stand whose start names none

def dev_people():
    return [{"name": n, "id": str(uuid.uuid5(uuid.NAMESPACE_URL, "brain-dev/" + n))} for n in ("Ana", "Ben", "Cy")]
