- **A recording chunk sent twice is counted once.** When a bot sent a chunk again after a lost answer,
  the recording's `chunk_count` and `file_size_bytes` grew by that chunk twice, and every later read of
  the recording listed its stored chunks again instead of using its playable file directly. A chunk sent
  again now replaces itself in the counts, or, when an earlier try arrives late, changes nothing.
  Recordings counted twice before this keep their counts.
