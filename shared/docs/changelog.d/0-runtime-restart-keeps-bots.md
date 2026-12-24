- **A restart of the runtime no longer loses what it knew of running bots.** On Docker and Kubernetes it goes on telling
  meeting-api how each bot ended, and goes on enforcing the time limits, counted from the bot's start. Bots started before
  the upgrade are taken over as before, without these.
