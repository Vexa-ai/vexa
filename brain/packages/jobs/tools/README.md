# jobs/tools

The tools of agent work, by class name; an agent calls each in snake case (JobBeat is `job_beat`). The moves of a job
(`claim_agent_job`, `finish_agent_job`, …) come from its flow in `models/flows.py`, not from here.

| File | Declares |
|---|---|
| `new_agent_job.py` | filing a job: NewAgentJob, OnboardMe, UseRef, UseListRef, RequestPageUpdate, RequestWebUpdate, SaveWebUpdate, DispatchMcpTask; and JobRules, which reads a job's practice |
| `inbox.py` | Inbox; the rules a person keeps: SteerJob, TeachJob, ProposeRule, KeepRule, TurnOffRule, EditRule, SetBase; and JobBeat, TookJob, JobCursor |
| `followed.py` | Followed: which rules a finished job followed |
| `templates.py` | the step template MakeAgentJob, which other packages' tools use to file a job |
