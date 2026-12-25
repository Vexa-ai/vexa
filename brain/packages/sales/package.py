"""Sales · a sales desk: deals with companies, from the first talk to won or lost, each worth so much a month.

models/ says what a deal is and the stages it moves through, views/ how deals are listed and drawn, what Sales adds to a
company's page and the box it puts on the home page, tools/ what an agent may do with them.
"""
from pkg import Package

from .models import deal
from .views import deals
from .tools import deals

package = Package(
    "Sales", "1.0.0",
    uses={"Base": "^1.9.0", "Shell": "^3.4.0", "People": "^1.50.0"},
    audience="everyone",
)
