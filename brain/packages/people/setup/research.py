from jobs import JobPractice
from pkg import Seeded, text_file
from ..models.research import CompanyResearch
from .groups import PeopleRecords


class CompanyResearchPractice(Seeded):
    """The job points to the current practice, so an existing job also sees later edits."""
    kind = JobPractice
    inside = PeopleRecords
    public = True    # whoever works the job reads it; only this record, never People records
    body = {"job": "Research this company", "role": "any",
            "base": "Read the current CompanyResearch instruction with get_node, of operator, key record:people/company-research-record. Apply it to the record this job is about.",
            "version": "v1", "last_change": "Company research from People"}


class CompanyResearchRecord(Seeded):
    """the one CompanyResearch record"""
    kind = CompanyResearch
    inside = PeopleRecords
    public = True
    body = {"text": text_file("practices/research-company.md")}
