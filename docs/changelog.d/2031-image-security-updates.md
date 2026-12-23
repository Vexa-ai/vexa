- **The bot and Lite images take Ubuntu's security updates on every build (#2031).** Their `apt-get upgrade`
  step was reused from the build cache, so an image could ship weeks-old packages. The step now runs again
  whenever Ubuntu publishes a security update. Both images take one fixed version of the AWS
  CLI, 2.39.3.
