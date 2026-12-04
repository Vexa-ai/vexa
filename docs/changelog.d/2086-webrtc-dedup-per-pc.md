- **WebRTC capture: a remote audio track is no longer dropped because another connection used its id
  (#2086).** The audio hook deduplicates by track object, not by track id. Seen live: Janus names every
  participant's track `janus0`, and each now gets a channel. A reconnect is covered by a unit test only.
