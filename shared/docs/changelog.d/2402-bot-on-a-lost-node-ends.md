- **A meeting whose bot ran on a Kubernetes node that stopped answering now ends.** The cluster marks such a bot's
  Pod for deletion but cannot confirm it, so the runtime kept the bot as running and the meeting never ended. When
  the cluster has not confirmed the Pod's end a minute past its deletion deadline, the runtime now reports the bot
  as stopped and its meeting ends. Whether the bot's container still runs on that node is not known.
