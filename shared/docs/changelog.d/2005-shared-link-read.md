- **A shared meeting reads by its link however many meetings came after it.** A transcript viewer or workspace
  member who could see more than 50 newer meetings on the same platform got `404` when reading an older shared
  meeting by its link. The link now finds the newest meeting on it they may read; a meeting whose transcript was
  deleted is passed over, and when it is the only one, the answer is still `410`.
