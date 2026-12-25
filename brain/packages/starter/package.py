"""Starter · an example package: meetings, people, companies and deals.

models/ says what can exist, views/ how it is drawn, tools/ what an agent may do.
"""
from pkg import Package

from .models import crm, gateway, meeting
from .tools import crm, gateway, meetings
from .views import pages

package = Package("Starter", "1.0.0", uses={"Base": "^1.0", "Shell": "^3.0"})
