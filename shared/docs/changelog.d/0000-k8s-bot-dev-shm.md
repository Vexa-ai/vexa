- **Meeting bots on Kubernetes get a real `/dev/shm`.** Every bot Pod mounts a memory-backed volume
  there, 2Gi by default as on Compose and Lite, in place of the container runtime's usual 64Mi. Set
  another size, or `0` for none, with `RUNTIME_K8S_BOT_SHM_SIZE` on the runtime. It counts against the
  bot's memory limit. See [Kubernetes](/deployment-kubernetes).
