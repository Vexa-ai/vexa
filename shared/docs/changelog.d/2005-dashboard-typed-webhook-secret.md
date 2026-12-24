- **A webhook secret you type on the Webhooks page is saved.** The signing secret field starts empty, with the stored
  secret's mask as its hint; a secret you type there is saved with the endpoint, and leaving it empty keeps the stored
  one. An endpoint saved with no secret at all gets one made for it, which is not shown: rotate it to read a new one.
  Before, a typed secret was never sent.
