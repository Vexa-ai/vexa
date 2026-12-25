from base import Filed
from pkg import Field, Ref, Tool, arg, do
from ..models.company import Company
from ..models.person import Person


class KeepPicture(Tool):
    """Keep a small copy of a public photo or logo, then show it with set_photo or set_logo (url /v1/bytes/<the id this answers>):
    the app draws only pictures it keeps. Shrink it first to at most 176 pixels a side. A photo: public and professional
    (their company's site, a conference, LinkedIn), never personal social media, and only when the page itself says who it shows."""
    name = Field(max=120, required=True, note="whose it is: Photo of Ruth Ames")
    content = Field(max=60000, required=True, note="the picture, base64, no data: prefix")
    content_type = Field(values=["image/png", "image/jpeg", "image/webp"], required=True)
    source = Field(max=500, required=True, note="the public page or address it came from, https")
    steps = [do.create(as_="picture", body={"kind": "Picture", "name": arg.name, "content": arg.content, "encoding": "base64", "content_type": arg.content_type, "source": arg.source}),
             do.link(Filed, frm="picture", to={"$account": "people"})]


class SetPhoto(Tool):
    """A person's photo: a public, professional image (LinkedIn, their company site, Google), with where it came from; keep
    it with keep_picture first. Never personal social media. The person's page, the org chart and lists show it in place of their initials."""
    person = Ref(Person, required=True)
    url = Field(max=500, required=True, note="/v1/bytes/<the id keep_picture answered>; another site's address is not drawn")
    src = Field(values=["linkedin", "google", "site", "upload", "other"], required=True)
    steps = [do.fact(on=arg.person, body={"kind": "photo", "url": arg.url, "src": arg.src})]


class ClearPhoto(Tool):
    """Take a person's photo away: their initials show again."""
    person = Ref(Person, required=True)
    steps = [do.fact(on=arg.person, body={"kind": "photo_removed"})]


class SetLogo(Tool):
    """A company's logo from its own site (favicon or site header) or LinkedIn, with where it came from; keep it with keep_picture first."""
    company = Ref(Company, required=True)
    url = Field(max=500, required=True, note="/v1/bytes/<the id keep_picture answered>; another site's address is not drawn")
    src = Field(values=["site", "linkedin", "upload", "other"], required=True)
    steps = [do.fact(on=arg.company, body={"kind": "logo", "url": arg.url, "src": arg.src})]


class ClearLogo(Tool):
    """Take a company's logo away: its initials show again."""
    company = Ref(Company, required=True)
    steps = [do.fact(on=arg.company, body={"kind": "logo_removed"})]
