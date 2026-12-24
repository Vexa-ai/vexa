- **A piece of a transcript that the server failed to store is tried again.** When the Meeting API could not
  check or store it through a fault of its own, such as a missing key or Redis being away, it used to be
  dropped. It now waits in Redis and is tried again about once a minute, for up to an hour or 60 tries, so
  text may arrive late instead of never. After that it is dropped and `segment_entry_given_up` is logged. A
  piece with a bad signature or form is still refused at once.
