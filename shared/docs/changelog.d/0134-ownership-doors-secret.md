- **Ownership doors always need the internal secret.** `DEV_MODE` no longer opens admin-api's
  internal routes that change the admin role, a membership or a platform setting, or that read one
  named person's data.
