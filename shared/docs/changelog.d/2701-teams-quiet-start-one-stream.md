- **Teams: a call that starts in silence keeps capturing the meeting's one mixed stream.** The bot gave up the
  meeting mix after 20 seconds without sound even when nobody had spoken yet, and then captured every stream
  for the rest of the call. The mix is now given up only when another stream carried sound it did not, is taken
  back once it is heard, and a stream captured while the mix was missing is let go when the mix arrives.
