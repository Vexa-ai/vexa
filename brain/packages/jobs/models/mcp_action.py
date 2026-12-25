from base import TheGroup
from pkg import Access, Field, Node


class McpAction(Node):
    """The package-authorized entry points of one MCP task."""
    creator = Field(max=80, required=True)
    queue = Field(max=80, required=True)
    target = Field(max=80, required=True)
    practice = Field(max=200, required=True)
    instruction = Field(max=200, required=True)
    claim = Field(max=80, required=True)
    report = Field(max=80, required=True)
    rules = Field(max=80, required=True)
    rule_kind = Field(max=80, required=True)
    receipt = Field(max=80, required=True)
    finish = Field(max=80, required=True)
    fail = Field(max=80, required=True)
    profiles = Field(max=80, many=True, required=True)
    access = Access(see=TheGroup, change=TheGroup)

    class Meta:
        title = ["creator"]
