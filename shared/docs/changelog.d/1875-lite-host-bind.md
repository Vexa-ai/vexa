- **Lite can listen on this machine only (#1875).** `make -C meetings/shared/deploy/lite up HOST_BIND=127.0.0.1` publishes its
  ports on that address. Without it they are published on every interface, as before.
