- **The runtime's check for ended bots no longer grows with the Docker host's history, and sees the
  last bot go.** Every 10 s it asks Docker for running containers only, instead of listing and
  inspecting every exited bot container. When a bot's container has exited (Docker) or its Pod is gone
  (Kubernetes) and no other bot runs, its end is now reported within about 10 s instead of waiting for
  someone to ask.
