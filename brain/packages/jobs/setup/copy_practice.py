from pkg import Seeded, text_file
from ..models.job_practice import JobPractice
from ..models.mcp_action import McpAction
from ..models.role import Role
from .groups import JobRecords

# public: a practice, a role and an action are the package's own words, read by whoever works a job; only that record is, never
# Job records. Every install writes them as shipped. A person steers a practice with rules of their own (JobRule), never by editing it.


class CopyPractice(Seeded):
    """"Copy" (ref intent copy): answer with the record's ref and, when asked, its text, leaving private statements out. It never
    sends anything itself. The person steers it."""
    kind = JobPractice
    inside = JobRecords
    public = True
    body = {"job": "Copy", "role": "any", "intent": "copy", "base": text_file("practices/copy.md"),
            "version": "v1", "last_change": "Vexa's default, from Jobs"}


# ── Page refs: a page's button copies @vexa/<record id>/<intent>; pasted to any agent with the brain's MCP, use_ref files its job ──
class UpdatePagePractice(Seeded):
    """"Update this page" (ref intent update, any record kind: the fallback when the record's package seeds none for its kind): make
    the page's weak parts better, re-read stale sources, rewrite its statements, each change cited; report what changed and what is
    still weak. The person steers it (teach_job, steer_job)."""
    kind = JobPractice
    inside = JobRecords
    public = True
    body = {"job": "Update this page", "role": "any", "intent": "update", "base": text_file("practices/update-this-page.md"),
            "version": "v1", "last_change": "Vexa's default, from Jobs"}


class WorkTheQueuePractice(Seeded):
    """How a session works a role's jobs (ref intent watch on a Role): one waiting job after another, the first claim wins. The person
    steers it."""
    kind = JobPractice
    inside = JobRecords
    public = True
    body = {"job": "Work the queue", "role": "any", "intent": "watch", "record_kind": "Role", "base": text_file("practices/work-the-queue.md"),
            "version": "v1", "last_change": "Vexa's default, from Jobs"}


class AnyRole(Seeded):
    """The role for the jobs any session may take (role any)."""
    kind = Role
    inside = JobRecords
    public = True
    body = {"key": "any", "name": "General agent", "about": "Takes every job that no other role names, and the page refs people pasted and left.",
            "consumes": ["*"], "needs": "The brain's tools", "audience": "Anyone in the group",
            "bootstrap": "This role, then the practice \"Work the queue\". Each job names its own practice."}


class MakeViewPractice(Seeded):
    """Make a view on the requested table. The practice distinguishes presentation from row selection."""
    kind = JobPractice
    inside = JobRecords
    public = True
    body = {"job": "Make a view", "role": "any", "intent": "view", "base": text_file("practices/make-a-view.md"),
            "version": "v1", "last_change": "Vexa's default, from Jobs"}


class WriteThisPractice(Seeded):
    """"Write this" (ref intent write): research the named thing from sources, create its record, answer with its id. The person
    steers it."""
    kind = JobPractice
    inside = JobRecords
    public = True
    body = {"job": "Write this", "role": "any", "intent": "write", "base": text_file("practices/write-this.md"),
            "version": "v1", "last_change": "Vexa's default, from Jobs"}


class MakeRecordPractice(Seeded):
    """"Make a record" (ref intent new, a list's "Add <kind>": @vexa/list:<name>/new): ask the person what the new record is, create
    it with that list's Type's own create tool, never inventing a field, and open it. The person steers it."""
    kind = JobPractice
    inside = JobRecords
    public = True
    body = {"job": "Make a record", "role": "any", "intent": "new", "base": text_file("practices/make-a-record.md"),
            "version": "v1", "last_change": "Vexa's default, from Jobs"}


class MakeSpacePractice(Seeded):
    """"Make a space" (ref intent space): ask its goal, number and date, create_space, answer with its id. The person steers it."""
    kind = JobPractice
    inside = JobRecords
    public = True
    body = {"job": "Make a space", "role": "any", "intent": "space", "base": text_file("practices/make-a-space.md"),
            "version": "v1", "last_change": "Vexa's default, from Jobs"}


class CompanyResearchAction(Seeded):
    """Bind the existing user job to its current package instructions. No prompt copy."""
    kind = McpAction
    inside = JobRecords
    public = True
    body = {"creator": "request_company_research", "queue": "AgentJob", "target": "Company",
            "practice": "record:people/company-research-practice",
            "instruction": "record:people/company-research-record",
            "claim": "claim_agent_job", "report": "job_beat", "rules": "job_rules", "rule_kind": "JobRule",
            "receipt": "followed", "finish": "finish_agent_job", "fail": "fail_agent_job",
            "profiles": ["research", "default", "meetings"]}
