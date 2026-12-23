- **Jitsi: bots work in rooms embedded in an iframe, such as JaaS and Brave Talk (#1513).** There the
  whole conference lives in a cross-origin `<iframe>`, and the bot looked only at the page around it:
  it stayed on the prejoin screen, or joined and transcribed nothing. Joining, the room password,
  admission, removal, leaving, capture, recording, the microphone button and chat now all go to the
  frame that holds the conference, and to no other. Send `platform` and `meeting_url` for these
  rooms: a bare link on a host such as `talk.brave.com` is not recognised as Jitsi.
