from pkg import Field, Node


# Flow (pkg/flows.py): the stages a record moves through, each active, resting or final; its moves, each with who may make
# it and the act it needs; the fields it adds and the stages they may be edited in; stall hours on active stages. A Type is
# put on a Flow with `flow = <the Flow>`: its records carry `stage`, may carry `due`, and the Kind/2 the core checks them
# against gets the moves. Connection (pkg/connections.py): an outside service a package declares, reached only through the
# broker; a Type made from outside names its key (Meta key), unique within its owner's group's key space.


class Named(Node):
    """A record a person reads: a name, a line about it, and where it came from."""
    name = Field(max=80)
    about = Field(max=400)
    sources = Field(shape=["URL or node id"])

    class Meta:
        abstract = True
