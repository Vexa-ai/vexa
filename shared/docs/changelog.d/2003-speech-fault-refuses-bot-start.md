- **A bot start is refused while the deployment's speech service rejects its token or cannot pay, and allowed again
  about three minutes after it is fixed.** The start read the speech check's fault for only 60 seconds of each 15-minute
  check, so most bots still started and ended their meetings with no transcript. While a fault stands, the check now
  runs again every three minutes.
