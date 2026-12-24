# join/src/nextcloudtalk — Nextcloud Talk join flow

Community-contributed: written by a contributor, off until you turn it on.

The bot joins as a signed-in Nextcloud user: Talk has no guest path into a private room. The
runtime gives every Talk bot one deployment account (`NEXTCLOUD_BOT_USER`, `NEXTCLOUD_BOT_PASSWORD`
as an app password) and the hosts it may use (`VEXA_NEXTCLOUD_HOSTS`, https only). Any holder of a
Vexa API key can send the bot into every room that account is a member of, so invite it only where
recording is wanted. It joins only a running call, with mic and camera off. Admission, lobby and
removal read Talk's OCS room state; an empty call ends through the bot's aloneness rule
(`BOT_ALONE_SILENCE_WINDOW_MS`, default 10 min).

A channel is named from the tile whose `<video>` holds its track. Speaker view and a paged grid
show no tile for some participants, so their channels stay unnamed.
