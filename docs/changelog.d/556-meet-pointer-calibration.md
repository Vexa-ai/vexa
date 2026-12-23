- **Google Meet: the pointer lands on "Ask to join" (#556).** The bot worked out where the page sits on
  the screen from the first mouse event it saw, so a slow page or a browser toolbar could shift every
  click off the button. It now waits for the event of each move, uses the result only when two moves
  agree, and presses only when the page itself reports the pointer on the button. Otherwise it uses
  the browser's own click, as it already did after a failed attempt.
