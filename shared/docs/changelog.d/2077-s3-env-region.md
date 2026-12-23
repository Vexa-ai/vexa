- **`make login` saves the bot session on a host that is not on AWS (#2077).** Every `aws` call
  for session storage now runs with a region (`us-east-1` unless `AWS_DEFAULT_REGION` is set), so
  the CLI no longer spends about 12 s asking the EC2 instance-metadata endpoint for one. That delay
  outlasted the 10 s per-file upload timeout, so a successful sign-in saved no session files. Bot
  session restores and write-backs skip the same delay.
