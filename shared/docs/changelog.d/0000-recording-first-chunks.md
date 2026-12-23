- **A recording keeps its first chunks when they arrive together.** First audio and video chunks
  sent at the same moment could each be stored under a recording id of its own; the recording then
  lacked a chunk that carries a file header. A session's chunks now always share one id.
