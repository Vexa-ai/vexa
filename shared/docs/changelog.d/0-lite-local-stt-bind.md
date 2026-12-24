- **Lite: the local speech server answers on this machine only.** With `LOCAL_STT=1` its port 8083 is published on
  `127.0.0.1`, and its web page is off. Lite itself reaches it as before. To call it from another machine, start with
  `HOST_STT_BIND=0.0.0.0`. A server that is already running keeps its old address until `make -C meetings/shared/deploy/lite down`
  and `up`. See [Lite](/deployment-lite).
- **Lite: `LOCAL_STT=1` makes its speech image at the first start.** It is the same server with a current list of certificate
  authorities (CVE-2026-144304), made in seconds; this needs pypi.org once. `WHISPER_IMAGE=<image>` runs one of your own instead.
