from pkg import View, at, each, it, links, ui, view
from ..models.company import Company
from ..models.geography import Country, Region
from ..models.industries import Industry, Sector


class CountryView(View):
    on = Country
    residents = each(links(it, Country.people), key=str(at.id), name=str(at.body.name))
    regions = each(links(it, Country.region), key=str(at.id), name=str(at.body.name))
    companies = each(links(it, Country.companies), order_by=at.body.name,
                     key=str(at.id), name=str(at.body.name), domain=str(at.body.domain),
                     people=each(links(at, Company.employees), order_by=at.body.name,
                                 key=str(at.id), name=str(at.body.name)))
    page = ui.frame(title=it.name, meta=[{"value": it.code}], kids=[
        ui.section(title="Region", look="plain", quiet="on", kids=[ui.refs(items=view.regions, look="rows", quiet="on")]),
        ui.section(title="People based here", quiet="on", look="plain", kids=[ui.refs(items=view.residents, look="rows", quiet="on")]),
        ui.section(title="Companies headquartered here", count=view.companies, look="plain", kids=[
            ui.table(columns=[{"key": "name", "label": "Company", "as": "ref"},
                              {"key": "domain", "label": "Website", "as": "text"},
                              {"key": "people", "label": "People at this company", "as": "text"}],
                     rows=view.companies, empty="No companies linked yet")])])


class RegionView(View):
    on = Region
    countries = each(links(it, Region.countries), order_by=at.body.name,
                     key=str(at.id), name=str(at.body.name),
                     companies=each(links(at, Country.companies), key=str(at.id), name=str(at.body.name)))
    page = ui.frame(title=it.name, kids=[
        ui.section(title="Countries", count=view.countries, look="plain", kids=[
            ui.table(columns=[{"key": "name", "label": "Country", "as": "ref"},
                              {"key": "companies", "label": "Companies", "as": "text"}],
                     rows=view.countries, empty="No countries linked yet")])])


class IndustryView(View):
    on = Industry
    sectors = each(links(it, Industry.sector), key=str(at.id), name=str(at.body.name))
    companies = each(links(it, Industry.companies), order_by=at.body.name,
                     key=str(at.id), name=str(at.body.name), sub=str(at.body.domain))
    page = ui.frame(title=it.name, kids=[
        ui.section(title="Sector", look="plain", quiet="on", kids=[ui.refs(items=view.sectors, look="rows", quiet="on")]),
        ui.section(title="Companies", count=view.companies, look="plain", kids=[
            ui.refs(items=view.companies, look="rows", empty="No companies linked yet")])])


class SectorView(View):
    on = Sector
    organizations = each(links(it, Sector.companies), key=str(at.id), name=str(at.body.name))
    industries = each(links(it, Sector.industries), order_by=at.body.name,
                      key=str(at.id), name=str(at.body.name),
                      companies=each(links(at, Industry.companies), key=str(at.id), name=str(at.body.name)))
    page = ui.frame(title=it.name, kids=[
        ui.section(title="Companies", count=view.organizations, look="plain", kids=[ui.refs(items=view.organizations, look="rows")]),
        ui.section(title="Industries", count=view.industries, look="plain", kids=[
            ui.table(columns=[{"key": "name", "label": "Industry", "as": "ref"},
                              {"key": "companies", "label": "Companies", "as": "text"}],
                     rows=view.industries, empty="No industries linked yet")])])
