from pkg import Field, List, Shape


class SidebarEntry(Shape):
    """One entry a package lists in the sidebar, as its Entry declares it: a Type's records (kind), or a list the Shell draws
    (reads). A fixed entry shows for everyone the package is available to; a last one goes at the end."""
    label = Field(max=80, required=True)
    kind = Field(max=80, note="one of kind and reads")
    reads = Field(values=["waiting", "shared", "settings", "members"], note="one of kind and reads")
    fixed = Field(values=[True])
    last = Field(values=[True])
    hide_empty = Field(values=[True], note="listed only while its count is not zero")
    admin = Field(values=[True], note="an agent or admin page: under More, in its own group (pkg ENTRY_FLAGS)")
    icon = Field(max=40, note="one of the Shell's icons")
    under = Field(max=24, note="which of the app's top places it sits under, the Shell's own id (pkg Entry under); none: under Settings")
    order = Field(max=65, note="the field its kind is listed by, A to Z (\"-\" before it: Z to A): one of the Type's list_orders")
    columns = Field(max=64, many=True, note="the fields its kind's list shows as table columns: the Type's list_columns")
    rank = Field(note="where it sits among the section's entries, 1 to 99")
    command = Field(note="the press drawn above its list: the Entry's command (label, connection, call, ask, placeholder)")
    view = Field(note="how its list is drawn: the Entry's view (columns, sub, tones, about...)")


class SidebarSection(Shape):
    """One section of a package's sidebar."""
    section = Field(max=40, required=True)
    entries = List(SidebarEntry)


class Expect(Shape):
    """How often one of a package's automations or connections is expected to succeed."""
    what = Field(values=["automation", "connection"], required=True)
    name = Field(max=120, required=True)
    every = Field(required=True, note="seconds")
    tier = Field(values=["public", "private"], note="a connection's source tier, as pkg writes it (pkg/connections.py); none on an automation")


class AudienceGets(Shape):
    """One audience the Audiences package declares: its core Group, whose members get the packages it gets."""
    name = Field(max=80, required=True)
    id = Field(max=40, required=True, note="the audience's Group; a member of it gets its packages")
    gets = Field(many=True, max=80, note="package names")
    signup = Field(max=80, note="the path a sign-in starts at to land in it")
    run_by = Field(values=["operator"], required=True, note="who adds its members")
