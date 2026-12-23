# deploy/aws-cli — the AWS CLI in the images that run a bot

A signed-in bot restores its stored browser session with `aws s3`. The bot image
(`meetings/bot/Dockerfile`) and the Lite image (`meetings/shared/deploy/lite/Dockerfile.lite`) both run
`install.sh`, mounted for that one build step, on x86_64 and aarch64.

`install.sh` names the version it installs; to move it, change the number there. AWS publishes no
checksum for the zip; it signs it. `install.sh` checks that signature with `gpgv`
against `aws-cli-team.asc` and fails the build when it does not match.

`aws-cli-team.asc` is the AWS CLI Team key from
[AWS's install guide](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html):
fingerprint `FB5D B77F D5C1 18B8 0511 ADA8 A631 0ACC 4672 475C`, expiring 2027-07-01. When AWS renews or
replaces the key, copy the new block from that page and check its fingerprint against the page;
`meetings/shared/deploy/lite/tests/offline/test_image_supply.py` holds the file to the fingerprint above.
