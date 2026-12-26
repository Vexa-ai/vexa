- **Delivery History shows a webhook that a retry delivered or gave up.** A delivery whose first send failed
  kept showing `queued`, even after a retry delivered it or gave it up. Each retry that ends, and each delivery
  given up after waiting a day, now adds its outcome to the meeting owner's history.
