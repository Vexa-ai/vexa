- **Helm: the bundled Redis can run without root (#1330).** Set `redis.podSecurityContext` to start it as
  the image's own user; it then drops every capability, as the other services do. Off by default.
