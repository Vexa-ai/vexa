- **The sitemap and robots name the deployment's own address.** A self-hosted dashboard no longer
  points search engines at the hosted service: both are made when asked for, from the public
  address the deployment sets (`NEXTAUTH_URL`, or `NEXT_PUBLIC_APP_URL` / `NEXT_PUBLIC_BASE_URL`),
  and name none when it sets none. The sitemap lists the sign-in page only.
