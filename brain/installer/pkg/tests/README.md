# pkg/tests

Each runs on its own, with no brain: a fake brain stands in for the core's reads and writes. Run them from brain/. They install
the example packages of brain/packages and the test packages below; PKG_PACKAGES names another packages folder. A check of what one
package says belongs beside that package, in its own tests/ folder: `pkg install` runs it there.

    python3 installer/pkg/tests/install_test.py      the install, end to end: Base, packages over it, substrate, tools, Shell
    python3 installer/pkg/tests/used_range_test.py   a used package against the range the using one declares: newer disk sources in range install, compiled against the installed release; out of range or none, refused by name
    python3 installer/pkg/tests/installed_declares_test.py   installed:<Package>.declares: the release's compiled declarations, none: no field
    python3 installer/pkg/tests/behaviour_test.py    Flows, keys, Connections and Automations: Feed on Base, each part against its contract
    python3 installer/pkg/tests/view_test.py         a View compiles to its page and read, and refuses what the Shell cannot draw
    python3 installer/pkg/tests/own_read_test.py     own(): the viewer's own record as a View's read (one row), and a links item's query
    python3 installer/pkg/tests/hot_install_test.py  the one install path: order, lock, bump refusal, token race, "bound" split, boundary, real data
    python3 installer/pkg/tests/wire_test.py         sign-in, live reads, one batch, and the install loop end to end
    python3 installer/pkg/tests/origin_test.py       which brain: --brain, else $VEXA_BRAIN, else the one sign-in's origin; no default
    python3 installer/pkg/tests/kind_shape_test.py   every Kind/2 and seeded record against the core's b2_kind_bad and b2_shape
    python3 -m pytest installer/pkg/tests/fits_test.py
    python3 installer/pkg/tests/tool_own_keyed_test.py  a tool's keyed create in the caller's own space (own_key), its re-press
                                                    (existing="unend"), its filing in the caller's own collection ($account), do.end(on=it)
    python3 installer/pkg/tests/now_minutes_test.py     the clock value: now(), now(days=N), now(minutes=N) in automations, now() and
                                                    now(minutes=N) in tools; refusals, and the hold until the core takes plus_minutes
    python3 installer/pkg/tests/tool_keyed_test.py      a tool's create keyed by its inputs, key=keyed(arg.a, ...) or keyed_by(arg.ref, "field"),
                                                    and its refusals (undeclared input, keyed_by on a Field, in an Automation, with own_key)
    python3 installer/pkg/tests/collection_space_test.py  a Collection keyed in a Group's key space (space = <a Group>): made there, every
                                                    scope, filing and hold naming it resolves to that id; idempotent; refused by name
    python3 installer/pkg/tests/group_automation_test.py  a Group's members = ["@automation"]: the package's identity a member of its own
                                                    Group, said in the plan, ended when dropped and at uninstall; refused elsewhere
    python3 installer/pkg/tests/seeded_public_test.py     Seeded public = True: that one record seen by "all", never its Collection; refused
                                                    with once; said per record (public: <key>); ended when dropped and at uninstall
    python3 installer/pkg/tests/collection_name_test.py   a Collection's name = "<text>" (else its class name): kept, idempotent, a rename
                                                    is an edit of that field on the same record; refused when not text
    python3 installer/pkg/tests/written_by_test.py      Meta written_by = [<Tool>, ...]: no other tool, automation or mapping of any package writes the Type

`where.py` says where things are and makes `import pkg` work; `fake.py` is the brain in memory, for any package's tests.
`packages/2_sample/` is the package they install on Base and Shell; `packages/1_feed/` the one behaviour_test installs on Base.
