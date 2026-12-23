- **A bot whose first page load hits a network error tries again.** A failed name lookup or a refused or
  reset connection ended the join at once. The bot now loads the page again up to three times over
- **A bot whose first page load hits a network error tries again.** A failed name lookup, a refused or
  reset connection, or a socket that lost its connection (#1739) ended the join at once. The bot now loads the page again up to three times over
  about 17 seconds, on Google Meet, Teams, Zoom and Jitsi. If every try fails, the reason names the
  network error: `navigation_network_error: net::ERR_…`.
