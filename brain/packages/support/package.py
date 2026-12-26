"""Support · a support desk: tickets from companies, from the moment one comes in until it is solved.

models/ says what a ticket is and the stages it moves through, views/ how tickets are listed and drawn, what Support adds to a
company's page and the box it puts on the home page, tools/ what an agent may do with them.
"""
from pkg import Package

from .models import ticket
from .views import tickets
from .tools import tickets

package = Package(
    "Support", "1.0.0",
    uses={"Base": "^1.9.0", "Shell": "^3.4.0", "People": "^1.50.0"},
    audience="everyone",
)
