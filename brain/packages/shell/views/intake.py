from pkg import Component, Items


class Intake(Component):
    """A file or a folder the viewer picks becomes records in this page's record. It is read in their browser, in a thread of
    its own (ui/files.js), never sent anywhere, and written as them, a few records a request (ui/intake.js): only who loads it sees it,
    the same file again makes nothing twice, a load that stopped goes on when the file is picked again, and Remove ends the page's
    record with all that was loaded into it. forms: a row for each export it knows, what the files look like (ui/files.js's head says
    each field). writes: which records an item becomes and how each field is filled (ui/intake.js's head). words: every word it shows,
    by key. A new export of a known shape is a new row, never code."""
    forms = Items("key", "name", "shape", open=True, required=True)
    writes = Items("shape", "kind", "fields", open=True, required=True)
    words = Items("key", "text", required=True)
