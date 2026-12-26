- **Webhooks and calendar feeds reach a host whose first address does not answer.** When a webhook or
  calendar host resolves to several addresses, the next checked address is now tried when one refuses
  the connection, has no route, or does not connect within the connect timeout, so a host whose first
  address is an unreachable IPv6 address still gets its deliveries over IPv4. An address that does not
  answer costs the whole connect timeout before the next is tried. Before, only the first address was
  dialled.
