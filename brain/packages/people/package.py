"""People, organizations and their relationships."""
from pkg import Package
from .models import company, domains, geography, industries, needs, notes, person, research, resources
from .views import company, directories, needs, person
from .tools import resources, classifications, company, needs, person, pictures, research, sources
from .setup import domains, groups, keys, research
from .automations import domains

package = Package(
    "People", "1.50.1",
    uses={"Base": "^1.9.0", "Shell": "^3.2.10", "Jobs": "^1.15.0"},
    files=["practices/*.md"],
    audience="everyone",
    rules=["Keep unrecognized legacy values until their linked records and evidence are verified."],
)
