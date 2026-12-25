"""Hiring · a hiring desk: candidates for open roles, from the first contact to hired or declined, with their next interview.

models/ says what a candidate is and the stages they move through, views/ how candidates are listed and drawn, and the box it puts
on the home page, tools/ what an agent may do with them.
"""
from pkg import Package

from .models import candidate
from .views import candidates
from .tools import candidates

package = Package(
    "Hiring", "1.0.0",
    uses={"Base": "^1.9.0", "Shell": "^3.4.0", "People": "^1.50.0"},
    audience="everyone",
)
