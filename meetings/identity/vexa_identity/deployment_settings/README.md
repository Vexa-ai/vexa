# deployment_settings

The deployment-wide defaults under a person's own choices.

| File | Why it exists |
|---|---|
| `doors.py` | the two routes other services read and write the platform settings through |
| `effective.py` | a person's choice over the platform's default, field by field |
| `settings.py` | the platform settings table, key by key, and the one rulebook that cleans a write to it |
| `tests/` | the tests of this folder |
