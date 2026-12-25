- **Python client: `send-bot` gives the API the meeting link.** The client sent the link as `url`, which the API does not
  read, so the bot started without it. It is now sent as `meeting_url`. The API checks the link it now gets: it must be
  https and must not point at localhost or an IP address, or `send-bot` is refused with 422.
