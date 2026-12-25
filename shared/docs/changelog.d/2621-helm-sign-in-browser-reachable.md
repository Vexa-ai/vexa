- **Helm: a bot account can be signed in.** With `browser_bots` in `features`, bot accounts in the
  credential broker and the Kubernetes runtime, the chart renders a headless Service the runtime puts
  each sign-in browser Pod under, tells meeting-api that name, and opens port 6080 of those Pods to
  meeting-api alone. With any of the three off, none of it is rendered. See
  [Deployment on Kubernetes](/deployment-kubernetes) and [Bot accounts](/how-to/bot-accounts).
