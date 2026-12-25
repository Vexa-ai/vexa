from pkg import Collection, Seeded
from ..models.domains import EmailDomains
from .groups import PeopleRecords


class Companies(Collection):          # the Companies a brain's people share: only those filed here are indexed by domain
    key = "collection:companies"


class CompanyDomains(Collection):     # the first Company of each domain; nobody but People's own automations sees it
    name = "Domains of Companies"


class DomainIndex(Collection):        # the published index; another package's automations read it once it is named here (readers)
    name = "Domain to Company"


class EmailDomainsRecord(Seeded):
    """the one EmailDomains record: People's FREE_MAIL and its domain -> Company rule, as data an agent can read"""
    kind = EmailDomains
    inside = PeopleRecords
    once = True
    owns = ["free_mail", "rule"]
    body = {"free_mail": [
                "gmail.com", "googlemail.com", "yahoo.com", "ymail.com", "rocketmail.com", "yahoo.co.uk", "yahoo.co.in", "yahoo.co.jp", "yahoo.fr", "yahoo.de", "yahoo.es",
                "yahoo.it", "yahoo.com.br", "yahoo.ca", "outlook.com", "outlook.fr", "outlook.de", "outlook.es", "hotmail.com", "hotmail.co.uk", "hotmail.fr", "hotmail.de", "hotmail.es", "hotmail.it",
                "live.com", "live.co.uk", "live.fr", "live.nl", "msn.com", "icloud.com", "me.com", "mac.com", "aol.com", "proton.me", "protonmail.com", "pm.me", "tutanota.com", "tuta.io",
                "gmx.com", "gmx.de", "gmx.net", "gmx.at", "gmx.ch", "web.de", "t-online.de", "freenet.de", "mail.com", "zoho.com", "zohomail.com", "fastmail.com", "hey.com", "duck.com",
                "mail.ru", "inbox.ru", "list.ru", "bk.ru", "yandex.ru", "yandex.com", "ya.ru", "rambler.ru", "ukr.net", "qq.com", "foxmail.com", "163.com", "126.com", "sina.com",
                "naver.com", "daum.net", "hanmail.net", "rediffmail.com", "orange.fr", "wanadoo.fr", "free.fr", "laposte.net", "sfr.fr", "libero.it", "virgilio.it", "seznam.cz", "wp.pl",
                "o2.pl", "onet.pl", "interia.pl", "uol.com.br", "bol.com.br", "terra.com.br", "sapo.pt", "comcast.net", "verizon.net", "att.net", "sbcglobal.net", "bellsouth.net", "cox.net",
                "btinternet.com", "sky.com", "bigpond.com", "mailinator.com"],
            "rule": "A Person's email domain is the part after @, case set aside. A domain in free_mail names no company: leave it. "
                    "Else find kind Company whose domain is it: exactly one is the Person's Company, linked WorksAt (102) from the "
                    "Person; none or several: leave it. Never add a Company for a domain, never link by a name alone."}
