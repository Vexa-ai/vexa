- **Desktop: a meeting started again shows as active.** After a stop, starting the same meeting again left it
  `completed` in `GET /bots` and out of `live_sessions` in `GET /health`. A new connection now marks it active.
