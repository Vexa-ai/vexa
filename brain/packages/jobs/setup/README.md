# jobs/setup

What the install writes for Jobs.

| File | Declares |
|---|---|
| `groups.py` | JobRecords: Jobs' collection |
| `copy_practice.py` | the JobPractice records read from `practices/` (CopyPractice, UpdatePagePractice, WorkTheQueuePractice, MakeViewPractice, WriteThisPractice, MakeRecordPractice, MakeSpacePractice), the role AnyRole, and CompanyResearchAction |
| `guard_rules.py` | GuardRules and GuardPractices: the core's lease guards that keep the practices the person's; InboxJobsWaiting: the waiting jobs every tool reply names |
