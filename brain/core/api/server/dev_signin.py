"""The stand-in sign-in of a development stand; off everywhere else."""

import os
import psycopg

from core.api.request import transaction

DEV = os.environ.get("DEV_MOCK_SIGNIN") == "1"


def dev_people():
    """STAND ONLY: the people the stand's fixture cast names (fx.cast, loaded only by BOOTSTRAP_FIXTURE); none elsewhere"""
    people = []
    try:
        with transaction.tx(transaction.ALL) as c:
            for name, i in c.execute("SELECT name, id FROM fx.cast WHERE name IN ('root','admin_a','member_10','member_14','outsider','contractor') ORDER BY n"):
                people.append({"name": "fixture " + name, "id": str(i)})
    except psycopg.Error: pass
    return people


DEV_SIGNIN = """<!doctype html><meta charset="utf-8"><title>Dev sign-in</title>
<style>body{font:15px system-ui;margin:40px}button{display:block;margin:6px 0;padding:6px 12px;font:inherit}</style>
<h1>Dev stand sign-in</h1><div id="l"></div><script>
fetch("/dev/people").then(r=>r.json()).then(d=>d.people.forEach(p=>{var b=document.createElement("button");b.textContent=p.name;
b.onclick=async()=>{var t=(await (await fetch("/dev/token",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({sub:p.id})})).json()).token;
sessionStorage.setItem("brain.token",t);location.href="/panel"};document.getElementById("l").appendChild(b)}));
</script>"""
