- **`make destroy DESTROY=yes` also removes the stack's meeting bots.** The containers of finished bots kept the sound
  and words of their meetings after the stack was removed. They are now stopped and removed first: only the bots of this
  stack, found by the runtime's labels and the stack's own networks, never by name; another stack's bots on the same
  machine stay. Run it before `make down`, which leaves no way to tell this stack's bots from another's.
