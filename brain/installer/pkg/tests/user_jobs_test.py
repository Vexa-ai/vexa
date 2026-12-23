"""python3 pkg/tests/user_jobs_test.py · People 1.37.0, Base 1.3.0: a Company's page says the job it hires us for in words,
never "J4". The jobs are a brain's own data: UserJob records a person adds with add_user_job. A Company is linked to
its job with Base's HiresUsFor (164); set_user_job and clear_user_job make and take that link. The free-words job field stays."""
import json, os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.dirname(os.path.dirname(HERE)), HERE]
from where import PACKAGES, SAMPLES
from pkg.disk import from_disk
from pkg.compiler import compile_package

failed = 0
def check(name, ok, *why):
    global failed; failed += not ok; print(("ok  " if ok else "FAIL") + " " + name + ("" if ok else "  " + repr(why)[:400]))

pk = from_disk(PACKAGES, SAMPLES)
people, base = compile_package(pk, "people"), compile_package(pk, "base")
J = lambda c, k: json.loads(c[k])

kinds = J(base, "linkkinds.json")
check("1 Base declares HiresUsFor, code 164", kinds["names"].get("164") == "hires_us_for", kinds)

check("2 People seeds no UserJob: a brain's jobs are its own data, never the package's",
      not any("user-job" in k.lower() or b'"kind": "UserJob"' in v for k, v in people.items() if k.startswith("records/")))
kind = J(people, "kinds/UserJob.json")
check("5 a UserJob is name and words, each required; its code is optional (a person adds one with add_user_job, no code)", all(f in kind["fields"] and kind["fields"][f].get("required") for f in ("name", "words")) and "code" in kind["fields"] and not kind["fields"]["code"].get("required"), kind)

company = json.dumps(J(people, "types/Company.json"))
check("6 the Company page reads its job from the HiresUsFor link to a UserJob", '"user_job"' in company and "164" in company and '"UserJob"' in company)
check("7 one row says Job to be done (the linked job); the free words have their own label",
      company.count('"Job to be done"') == 1 and '"Job, in their words"' in company and company.index('"user_job"') < company.index('"Job, in their words"'))
calls = re.search(r'"calls": \{.*?\}\}', company)
check("8 the job is no call: the calls list reads About, never HiresUsFor", calls is None or "164" not in calls.group(0))

st, cl = J(people, "tools/set_user_job.json"), J(people, "tools/clear_user_job.json")
check("9 set_user_job links the company to the job, 164", st["calls"] == [{"op": "link", "src": {"$in": "company"}, "dst": {"$in": "job"}, "kind": 164}], st["calls"])
check("10 clear_user_job takes it off", cl["calls"] == [{"op": "unlink", "src": {"$in": "company"}, "dst": {"$in": "job"}, "kind": 164}], cl["calls"])
check("11 a job's page lists the companies that hire us for it", '"companies"' in json.dumps(J(people, "types/UserJob.json")))

ver = re.search(r'"People", "(\d+)\.(\d+)\.(\d+)"', open(os.path.join(PACKAGES, "2_people", "package.py")).read())
check("12 People is above 1.36.0 (the People line)", ver and tuple(map(int, ver.groups())) > (1, 36, 0), ver and ver.groups())
print("user jobs: %s" % ("all hold" if not failed else "%d FAILED" % failed))
sys.exit(failed > 0)
