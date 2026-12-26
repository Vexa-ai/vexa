- **A bot stop that Docker or Kubernetes refuses is no longer reported as done.** When the substrate refused or
  did not answer a stop or a delete, the runtime still reported the bot stopped or removed, so a bot could stay in
  its meeting while the meeting was shown as ended. The stop or removal now fails and the bot stays `stopping`.
  The runtime reports it stopped once its end is seen, tries a stop for a time limit again at its next round,
  and a stop asked again tries again.
