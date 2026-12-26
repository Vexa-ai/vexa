- **A transcription past its time limit stops working, not only answering.** A request that ran past
  `TRANSCRIPTION_TIMEOUT_S` was answered `504`, but the model went on with it in the background, so a few long
  recordings or a busy hour could take every thread of a worker and live meetings' audio was answered `504` too.
  The model now stops once the piece of audio it is decoding is done (on a CPU, up to about half a minute), and the
  worker takes new requests.
