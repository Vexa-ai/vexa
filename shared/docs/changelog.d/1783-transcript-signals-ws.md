- **`/ws` has no transcript signals (#1783).** They left with the service that wrote them. A subscribe that
  names `streams: ["signals"]` is answered with `invalid_subscribe_payload`, which says they were removed, and
  subscribes nothing. Leave `streams` out, or send `["transcript"]`. A subscribe that names no streams is unchanged.
