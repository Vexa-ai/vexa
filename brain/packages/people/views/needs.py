from base import HiresUsFor
from pkg import View, at, each, it, links, ui, view
from ..models.company import Company
from ..models.needs import UserJob


class UserJobView(View):
    """A job's page: what it means, and the companies that hire us for it."""
    on = UserJob
    companies = each(links(it, HiresUsFor, dir="in", kind=Company), key=str(at.id), name=str(at.body.name), sub=str(at.body.domain))
    page = ui.frame(title=it.name, lede=it.words, meta=[{"value": it.code}], kids=[
        ui.section(title="Companies", count=view.companies, quiet="on", look="plain", kids=[ui.refs(items=view.companies, look="rows", quiet="on")])])
