from pkg import Key


# ── The record keys of the domain index, in people:domains-group's key space: one record a domain ────────────────────────────
COMPANY_DOMAIN = Key("people:domains-group", "company_domain")


DOMAIN_COMPANY = Key("people:domains-group", "domain")


# the commonest personal mailboxes, which the index leaves out by itself: a condition list holds 16 at most, so the whole list is
# EmailDomainsRecord's, which agents read
FREE_MAIL = ["gmail.com", "googlemail.com", "yahoo.com", "outlook.com", "hotmail.com", "live.com", "icloud.com", "me.com", "proton.me", "protonmail.com", "gmx.com", "mail.ru", "yandex.ru", "yandex.com", "qq.com"]
