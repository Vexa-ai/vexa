- **Lite: the local speech server answers on this machine only.** With `LOCAL_STT=1` its port 8083 is published on
  `127.0.0.1`, and its web page is off. Lite itself reaches it as before. To call it from another machine, start with
  `HOST_STT_BIND=0.0.0.0`. A server that is already running keeps its old address until `make -C meetings/shared/deploy/lite down`
  and `up`. See [Lite](/deployment-lite).
