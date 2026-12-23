- **The bot and Lite images take Ubuntu's security updates on every build (#2031).** Their `apt-get upgrade`
  step was reused from the build cache, so an image could ship weeks-old packages. The step now runs again
  whenever Ubuntu publishes a security update. The bot's AWS CLI is pinned to 2.39.3 and checked against its
  SHA-256.
