- **Teams: during a long speech-to-text outage, the audio waiting for a retry is bounded, and one speaker's turn no
  longer waits on another's.** The audio held by requests waiting for a retry is bounded at ten minutes; past it the
  oldest windows are given up, reported as missing ranges with their reason, and not sent again. A turn that ends
  is finished as soon as its own requests are answered, not when every other speaker's are.
