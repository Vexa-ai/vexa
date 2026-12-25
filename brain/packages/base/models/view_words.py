from pkg import Field, Node


class ViewWords(Node):
    """Words a group's own space draws one Type with, over the package's neutral ones: seeded by the package that is that group's
    own (Seeded, filed in its Collection), so only who may see that Collection reads it. The Shell reads the reader's ViewWords
    once a page (GET /v1/find?kind=ViewWords), keeps those whose `on` is the Type it draws, and merges them in layer order, then
    by package name. It names no package of its own: pkg/compiler.py check_view_words checks what it holds, resolves `on` to the
    key of a Type the seeding package uses, and stamps package and layer. Base's, as Installed is: a record any layer may seed.
    Only the install writes it, as it writes Installed: pkg refuses a tool or an automation that makes one (Meta written_by), and
    the Shell takes only one the operator wrote (vouched) with the package and layer pkg stamps, as it takes Installed."""
    on = Field(max=80, required=True, note="the key of the Type it draws, e.g. type:Note; a package writes the Type's name, pkg writes its key")
    tree = Field(shape={}, note="words over the Type's Entry view.tree: its keys but link, role, sub, wait and answer (pkg/load.py tree_ok)")
    page = Field(shape={}, note="frame {chip_on, chip_words}; sections {title: {title, line, waits: {only, not_on, words, empty}}}")
    layers = Field(shape={}, note="{role: [{shape: checks|list|band|text, words, facts: {slot: fact kind}, blocks?, labels?, shares?, by?}]}: blocks on top of a record's page, by role; the Shell knows no fact kind")
    role = Field(max=64, note="the record's field whose value picks a layers entry, e.g. role_in_tree")
    package = Field(max=80, note="the package that seeds it: pkg writes it")
    layer = Field(integer=True, min=0, max=9, note="that package's layer: pkg writes it; the Shell merges lower layers first")

    class Meta:
        written_by = "install"
