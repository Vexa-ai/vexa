"""pkg · brain packages written as Python classes.

A package is one folder: `package.py` (its classes and its Package line) and the files it names. The compiler reads package.py
as a syntax tree and never runs it, so a package sent from outside is compiled without running anyone's code. Only literals are
allowed inside the declarations.
"""
from .sdk import *  # noqa
from . import old_names  # noqa
