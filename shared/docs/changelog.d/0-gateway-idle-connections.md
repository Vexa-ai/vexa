- **Fewer stray `502` answers from the gateway.** It could send a request on a connection that the service behind it was just
  closing for being unused. It now drops such connections first. A request that is under way when a service is stopped can still
  answer `502`.
- **The bot's and Lite's images are smaller by the brain's source files**, which nothing in them used.
