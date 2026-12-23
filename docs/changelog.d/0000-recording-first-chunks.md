- **Per-channel recordings keep their first chunk.** When a bot's first audio and channel chunks
  arrived together, each could be stored under a recording id of its own; the recording then lacked
  the chunk that carries the file header and its audio could not be played. A session's chunks now
  always share one id.
