from pkg import Field, Node


class Contribution(Node):
    """What a package adds at an extension point of another package's list or record page (pkg's Columns and
    PagePart, pkg/contributions.py): Custom extends App, and App never names Custom (each layer names only layers below it).
    One kind, a slot field: columns, joined columns on a list (part {joined}); section, titled sections on a record page (part
    {sections, read?}); home, a box on the home page (pkg's HomeBox, on page:home, part as the view catalog's homebox part says);
    planned: fields. The install alone writes it, at contribution:<folder>/<name>, filed in the
    contributor's Setup, with package, layer and release stamped. The Shell takes one the operator wrote (vouched), only while
    its package's Installed record is live and names that release, and merges it after the target's own: at most 6 joined
    columns on a list, each key once; each section title once on a page."""
    slot = Field(values=["columns", "section", "home"], required=True, note="what it adds: columns to a list, a section to a page, a box to the home; a later slot is one more value")
    on = Field(max=80, required=True, note="the key of the Type whose list or page it adds to, type:<Name>, or page:home for a home box; pkg writes it")
    part = Field(shape={}, required=True, note="columns: {joined: {kind, by, match, columns}}; section: {sections: [composition.v1 section], read?: a projection recipe}; home: {key, kind, title, where?, number?, split?, rows?, rank?, view?}")
    package = Field(max=80, required=True, note="the package that adds it: pkg writes it")
    layer = Field(integer=True, min=0, max=9, required=True, note="that package's layer: pkg writes it; the Shell merges lower layers first")
    release = Field(max=120, required=True, note="<package>@<version> that wrote it: drawn only while that release is installed")

    class Meta:
        written_by = "install"
