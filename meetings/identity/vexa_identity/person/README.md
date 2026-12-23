# person

Facts about one person: their settings, how they are reached, and the connections they keep.

The routes over a person's webhook, calendars, models and transcription are in `app.py`; the photo and the public
profile are groups of their own inside this one.

| File | Why it exists |
|---|---|
| `calendars.py` | a person's calendar connections |
| `notification_policy.py` | when and how a person wants to be notified outside the app; the delivery gate reads it |
| `photo/` | a person's photo: which one shows, how it is cleaned, where its bytes live |
| `profile/` | a person's public profile and the proof of their company's domain |
| `settings.py` | the settings identity owns about a person: the clock their times are stated in, which mail they want, and whether colleagues see them as active |
| `settings_doors.py` | the routes over a person's settings: the person's own (`/user/…`), the reads other services make by user id, the operator's one-time import, and identity's tool manifest |
| `tests/` | the tests of this folder |
| `transcription_prefs.py` | a person's transcription preference: their own speech-to-text endpoint, and the language their meetings are transcribed in |
| `transcription_probe.py` | check a person's speech-to-text endpoint with a real round trip: about a second of audio, the same request and the same verdicts the deployment's own endpoint gets at boot |
| `workspace_regime.py` | where a person's own workspace lives |
