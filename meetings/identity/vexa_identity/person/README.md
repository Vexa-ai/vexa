# person

Facts about one person: their settings, how they are reached, and the connections they keep.

The routes over a person's webhook, calendars, models and transcription are in `app.py`; the photo and the public
profile are groups of their own inside this one.

| File | Why it exists |
|---|---|
| `calendar_doors.py` | the person's routes over their calendar connections, and the one internal read that hands meeting-api's calendar sync every connection with its feed address |
| `calendars.py` | a person's calendar connections |
| `model_doors.py` | the routes over a person's model choices: their own, and the operator's for another user |
| `model_prefs.py` | a person's model choices: which model and endpoint their workspace turns run on, laid over the platform's defaults field by field |
| `notification_policy.py` | when and how a person wants to be notified outside the app; the delivery gate reads it |
| `participant_audio.py` | where a person's bots send each participant's live sound, and the secret both ends prove they hold |
| `participant_audio_doors.py` | the person's routes over that address |
| `photo/` | a person's photo: which one shows, how it is cleaned, where its bytes live |
| `profile/` | a person's public profile and the proof of their company's domain |
| `settings.py` | the settings identity owns about a person: the clock their times are stated in, which mail they want, and whether colleagues see them as active |
| `settings_doors.py` | the routes over a person's settings: the person's own (`/user/…`), the reads other services make by user id, the operator's one-time import, and identity's tool manifest |
| `tests/` | the tests of this folder |
| `transcription_doors.py` | the person's routes over their transcription preference |
| `transcription_prefs.py` | a person's transcription preference: their own speech-to-text endpoint, and the language their meetings are transcribed in |
| `transcription_probe.py` | check a person's speech-to-text endpoint with a real round trip: about a second of audio, the same request and the same verdicts the deployment's own endpoint gets at boot |
| `webhook.py` | a person's webhook: where meetings posts their events, the secret it signs with, and which events they asked for |
| `webhook_doors.py` | the person's routes over their own webhook |
| `workspace_regime.py` | where a person's own workspace lives |
