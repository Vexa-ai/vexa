- **Helm: `make probe SURFACE=helm` finds a default install.** It looked for `<release>-gateway`,
  `<release>-admin-api` and `<release>-secrets`, while the chart names them `<release>-vexa-<part>`, cut to
  63 characters. It now forms the chart's names. With `fullnameOverride` or `nameOverride`, set `FULLNAME` to
  that name (`<release>-<nameOverride>` for the latter); with `secrets.existingSecretName`, set `ADMIN_SECRET`.
