- **A key check no longer fails when its last-use stamp cannot be written.** When the stamp of a
  key's last use failed and was rolled back, the check then read the rolled-back rows again and
  could answer 500 instead of the key's identity. The answer is now read before the stamp, so a
  failed stamp only logs `last_used_not_stamped`.
