- **Dashboard: an API address may end in a slash.** The dashboard joins its paths to `VEXA_API_URL`
  and `VEXA_ADMIN_API_URL` as `<address>/path`, so with a slash at the end of either it asked for
  `//path`, which a server that does not merge slashes does not find: the session check, sign-in,
  meetings and webhooks then failed. The dashboard now drops that slash when it starts.
