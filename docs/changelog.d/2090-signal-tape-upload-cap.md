- **A captured-signal tape the bot was allowed to record is now also uploaded.** The uploader used a
  fixed 250 MB limit, so with a larger `VEXA_CAPTURE_SIGNAL_MAX_BYTES` on the bot every longer tape
  was recorded and then dropped. Both now read the same setting, and the recorder counts bytes on
  disk, so a tape stopped at its cap no longer ends slightly over it. The default stays 250 MB.
