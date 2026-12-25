from pkg import Field, List, Node
from .shapes import AudienceGets, Expect, SidebarSection


class Installed(Node):
    """One installed package: the release it runs, and what the Shell lists for it. The install writes it; nothing else does."""
    package = Field(max=80, required=True)
    release = Field(max=120, required=True, note="<package>@<version>")
    version = Field(max=40, required=True)
    digest = Field(max=64, required=True, note="the release's sha256")
    sidebar = List(SidebarSection, note="the sections the Shell lists for it")
    expects = List(Expect, note="its automations' and connections' expected intervals")
    audience = Field(values=["everyone"], note="who gets it, as its package.py declares: everyone, every group")
    audiences = List(AudienceGets, note="the Audiences package only: each audience and the packages it gets")
    declares = Field(shape={}, note="{key: value} of the release's own Declarations, from its compiled parts; none: no field")
    provides = Field(many=True, values=["view.catalog"], note="the roles it holds, as its package.py declares (pkg reads view.catalog's holder by this role)")

    class Meta:
        strict = True
