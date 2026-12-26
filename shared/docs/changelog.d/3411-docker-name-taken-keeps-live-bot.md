- **On Docker, starting a bot whose container name is taken no longer removes a live bot.** The runtime used to
  force-delete any container holding the name. It now looks first: this workload's running container is kept and
  returned, an ended one is replaced, and one that belongs to another stack or workload, or does not carry the
  runtime's labels, is left alone and the start fails with that reason. On Kubernetes, a Pod of the same name that another runtime started is no longer
  reached by stop or delete.
