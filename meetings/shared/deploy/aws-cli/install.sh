#!/bin/sh
# Install the AWS CLI v2 in an image, from AWS's own zip, only if AWS signed that zip.
#
# aws-cli-team.asc is the key AWS publishes for it. gpgv accepts a signature by a key in the keyring it
# is given and by no other, so that file is the whole trust decision; a zip or a signature that does not
# match ends the image build before anything is unpacked. The version is fixed, so a rebuild does not
# move it. Needs curl, unzip and gpgv.
set -eu

version=2.39.3
here=$(dirname "$0")
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
url="https://awscli.amazonaws.com/awscli-exe-linux-$(uname -m)-$version.zip"

curl -fsSL "$url" -o "$tmp/awscliv2.zip"
curl -fsSL "$url.sig" -o "$tmp/awscliv2.sig"
# gpgv reads a binary keyring: the armor's lines, header and checksum left out, are its base64.
sed -e '/^-----/d' -e '/^=/d' -e '/^$/d' "$here/aws-cli-team.asc" | base64 -d > "$tmp/aws-cli-team.gpg"
gpgv --keyring "$tmp/aws-cli-team.gpg" "$tmp/awscliv2.sig" "$tmp/awscliv2.zip"

unzip -q "$tmp/awscliv2.zip" -d "$tmp"
"$tmp/aws/install"
aws --version
