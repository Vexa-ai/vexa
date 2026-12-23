- **Upgrade straight from 0.10 (#1333).** `python -m admin_api.upgrade_from_0_10`, run by hand from the
  admin-api image, says what a 0.10 database needs and, with `--apply`, adds it. It deletes nothing and
  stops with the list when running meetings collide. See [Upgrading from 0.10](/upgrade-from-0-10).
