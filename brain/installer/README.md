# brain/installer — how a package reaches the brain

- [`pkg/`](pkg/): reads packages, makes their releases and sends them to the brain in one request.
- [`doubles/`](doubles/): stand-ins for the brain and the page reader, for the tests.
- [`alone.py`](alone.py): one package tried alone against those stand-ins: its `tests/alone.json`, or its pages at http://127.0.0.1:8931/panel.
- [`run_tests.py`](run_tests.py): every test of the installer and of the open packages; a part of `shared/checks/check full`.

It needs Python 3.10 or newer. For a package with a Connection it also needs jsonschema, at the version in
[`core/api/requirements.txt`](../core/api/requirements.txt): `python3 -m pip install jsonschema==4.26.0`. The brain image has it, so
`./brain packages` needs nothing more.
