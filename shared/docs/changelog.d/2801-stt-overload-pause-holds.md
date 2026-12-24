- **A bot sends nothing more to an overloaded speech service before its pause holds.** When a request was answered
  with an overload (429 or 503) while another window waited for its slot, that window went out at once, before the
  pause for the overload began. It now waits out the pause with the rest.
