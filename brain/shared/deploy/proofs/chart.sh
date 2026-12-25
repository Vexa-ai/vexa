#!/bin/bash
# shared/deploy/proofs/chart.sh · the local proof, one command, on a build host from the repository root:
#   shared/deploy/proofs/chart.sh          create kind cluster core-state-1120-k8s (node capped 4 CPUs / 6 GB), build+load image v1,
#                            throwaway Postgres (I4 rules), helm install (migrate hook), seeds via the API, API tests,
#                            verify job, upgrade to v2 under load, forward-only refusal, rollback to v1 under load, data intact.
#   shared/deploy/proofs/chart.sh down     delete the cluster and this proof's images (only ours, by name)
#   PQ_MODE=accept           brain-api runs BRAIN_PQ_MODE=accept; the API tests mint v2 (Ed25519 + ML-DSA-65) bearers (on a fresh cluster:
#                            a release already installed keeps its mode until the upgrade step)
# Results: results/deploy/*.log, results/deploy/chart.json. Local ports 18740/18741 (the stand's 18640/18641 stay untouched).
set -uo pipefail
cd "$(dirname "$0")/../../.."
export KUBECONFIG=${KUBECONFIG:-$HOME/.kube/config}   # the build host: the default kubectl reads k3s config otherwise
CL=core-state-1120-k8s; K="kubectl --context kind-$CL"; H="helm --kube-context kind-$CL"; IMG=brain-core-state-1120
OUT=results/deploy; mkdir -p $OUT; PY=.venv/bin/python; KEYS=$OUT/keys
STEPS=(); step() { echo "== $(date -u +%H:%M:%SZ) $*"; }
rec() { STEPS+=("{\"step\":\"$1\",\"ok\":$2,\"note\":\"$3\"}"); echo "   -> $1: $([ $2 = true ] && echo OK || echo FAIL) $3"; }
if [ "${1:-}" = down ]; then kind delete cluster --name $CL; docker rmi $IMG:v1 $IMG:v2 $IMG:ops-a $IMG:ops-b 2>/dev/null; exit 0; fi

step "schema steps"
G=$(shared/checks/gates/schema_steps.sh 2>&1); rc=$?; rec schema-steps $([ $rc = 0 ] && echo true || echo false) "$(echo $G | tr -d '"')"

step "cluster"
kind get clusters | grep -qx $CL || kind create cluster --name $CL --wait 120s >$OUT/kind.log 2>&1 || { echo "kind create failed"; exit 1; }
docker update --cpus 4 --memory 6g --memory-swap 6g $CL-control-plane >/dev/null && rec cluster true "node capped 4 CPU / 6 GB"

step "images v1, v2"
# V1_SQL=<dir>: v1 is built with that core/sql, its steps and ledger included, so upgrade v1 -> v2 applies the real steps in between.
for v in v1 v2; do
  ctx=.
  if [ $v = v1 ] && [ -n "${V1_SQL:-}" ]; then
    ctx=$(mktemp -d); tar -c --exclude=./results --exclude=./.venv --exclude=./spikes . | tar -x -C $ctx
    rm -rf $ctx/core/sql && cp -r "$V1_SQL" $ctx/core/sql
  fi
  docker build -q --memory 2g -f "$(ls $ctx/core/Dockerfile $ctx/shared/deploy/Dockerfile 2>/dev/null | head -1)" --build-arg BRAIN_BUILD=$v -t $IMG:$v $ctx >$OUT/build-$v.log 2>&1 || { cat $OUT/build-$v.log; exit 1; }
  [ "$ctx" != . ] && rm -rf "$ctx"
  kind load docker-image $IMG:$v --name $CL >/dev/null
done
rec images true "$(docker image ls $IMG:v1 --format '{{.Size}}')"

step "secrets + throwaway Postgres"
mkdir -p $KEYS; [ -f $KEYS/signer.mldsa65.key ] || $PY -m core.api.request.caller_tokens keygen $KEYS >/dev/null   # both pairs, Ed25519 and ML-DSA-65
pw() { $PY -c 'import secrets;print(secrets.token_hex(16))'; }
$K get secret brain-pg >/dev/null 2>&1 || $K create secret generic brain-pg --from-literal=postgres=$(pw) --from-literal=identity=$(pw) \
  --from-literal=meetings=$(pw) --from-literal=state=$(pw) >/dev/null
g() { $K get secret brain-pg -o jsonpath="{.data.$1}" | base64 -d; }
$K create secret generic brain-app --from-literal=dsn="host=brain-pg dbname=state user=core_app password=$(g state)" --dry-run=client -o yaml | $K apply -f - >/dev/null
$K create secret generic brain-migrate --from-literal=dsn="host=brain-pg dbname=state user=postgres password=$(g postgres)" --dry-run=client -o yaml | $K apply -f - >/dev/null
$K create secret generic brain-cursor --from-literal=cursor.key=$($PY -c 'from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())') --dry-run=client -o yaml | $K apply -f - >/dev/null
$K create secret generic brain-signer --from-file=signer.pub=$KEYS/signer.pub --from-file=signer.mldsa65.pub=$KEYS/signer.mldsa65.pub --dry-run=client -o yaml | $K apply -f - >/dev/null
$K create secret generic brain-dev --from-file=signer.key=$KEYS/signer.key --from-file=signer.mldsa65.key=$KEYS/signer.mldsa65.key --dry-run=client -o yaml | $K apply -f - >/dev/null
$K apply -f shared/deploy/proofs/postgres-local.yaml >/dev/null
$K rollout status deploy/brain-pg --timeout=180s >/dev/null && sleep 3
PGP=$($K get pod -l app=brain-pg -o name | head -1)
i4=$($K exec $PGP -- psql -U postgres -Atc "SELECT string_agg(datname||':'||has_database_privilege('public',datname,'CONNECT')::text, ' ' ORDER BY datname) FROM pg_database WHERE datname IN ('identity','meetings','state','postgres','template1'); SELECT string_agg(rolname||'='||rolconnlimit, ' ' ORDER BY rolname) FROM pg_roles WHERE rolname LIKE '%_app'" | tr '\n' ' ')
echo "$i4" | grep -q true && rec i4 false "$i4" || rec i4 true "$i4"

VALS="--set image.repository=$IMG --set secrets.appDsn.name=brain-app --set secrets.migrateDsn.name=brain-migrate --set secrets.signerPub.name=brain-signer --set secrets.cursorKey.name=brain-cursor \
 --set devMockSignin.enabled=true --set devMockSignin.signerKey.name=brain-dev --set migrate.bootstrapFixture=true \
 --set api.panelOrigin=http://localhost:18740 --set devMockSignin.webappOrigin=http://localhost:18741"
case "${PQ_MODE:-off}" in off) ;; accept) VALS="$VALS --set api.pqMode=$PQ_MODE --set secrets.signerPubPq.name=brain-signer --set devMockSignin.signerKey.pqKey=signer.mldsa65.key"
  export BRAIN_SIGNER_KEY_PQ=$KEYS/signer.mldsa65.key;; *) echo "PQ_MODE: off or accept (require cannot run the dev sign-in cookie)"; exit 1;; esac

step "install v1"
if $H status brain >/dev/null 2>&1; then rec install true "already installed (re-run)"; else
  $H install brain shared/deploy/helm/charts/brain $VALS --set image.tag=v1 --wait --timeout 5m >$OUT/install.log 2>&1; rc=$?
  $K logs job/brain-migrate >$OUT/migrate-v1.log 2>&1
  rec install $([ $rc = 0 ] && echo true || echo false) "$(tail -1 $OUT/migrate-v1.log)"
fi
$K get pods -o wide >$OUT/pods-v1.txt

pf() { [ -f $OUT/pf.pid ] && kill "$(cat $OUT/pf.pid)" 2>/dev/null; rm -f $OUT/pf.pid; true; }   # only our own port-forward, by pid
startpf() { pf; $K port-forward svc/brain-api 18740:8080 18741:8081 >$OUT/pf.log 2>&1 & echo $! >$OUT/pf.pid; sleep 3; }
startpf
export BRAIN_API=http://127.0.0.1:18740 WEBAPP=http://127.0.0.1:18741 BRAIN_SIGNER_KEY=$KEYS/signer.key BRAIN_SEED=$OUT/seed.json

step "seeds (through the API, as the operator)"
$PY "${PKG_SEED:?set PKG_SEED}/load.py" --out $OUT/seed.json >$OUT/seed.log 2>&1 && $PY shared/stand/fixtures/dev-stand/seed.py $OUT/seed.json >>$OUT/seed.log 2>&1; rec seeds $([ $? = 0 ] && echo true || echo false) "$(grep -i changed $OUT/seed.log | tail -1)"

T() { $PY "$@" >$OUT/t-$(basename $1 .py).log 2>&1; local rc=$?; rec "test:$(basename $1 .py)" $([ $rc = 0 ] && echo true || echo false) "$(tail -1 $OUT/t-$(basename $1 .py).log | tr -d '"' | cut -c1-120)"; }
step "API tests"
for t in core/tests/api/smoke.py core/tests/api/records/test_flow.py core/tests/api/mcp/test_endpoint.py core/tests/api/tools/test_tool_ops.py core/tests/api/server/test_account.py core/tests/api/server/test_landing.py; do T $t; done
CH=$(command -v google-chrome chromium-browser chromium 2>/dev/null | head -1); [ -n "$CH" ] && CHROMIUM=$CH T core/tests/api/server/test_render.py

step "verify (CronJob run now)"
$K create job verify-now --from=cronjob/brain-verify >/dev/null; $K wait --for=condition=complete job/verify-now --timeout=120s >/dev/null; rc=$?
$K logs job/verify-now >$OUT/verify.log; rec verify $([ $rc = 0 ] && echo true || echo false) "$(tr '\n' ' ' <$OUT/verify.log)"

SEEDNODE=$($PY -c "import json;print(json.load(open('$OUT/seed.json'))['frame'])")
datasig() { $PY - <<PYX
from core.tests.client import call, token; from core.api.records.keys import fid
st,b = call("GET","/v1/node/$SEEDNODE", tok=token(fid(1)))
print(st, b.get("rev"), len(b.get("body","")) if isinstance(b,dict) else b)
PYX
}
D0=$(datasig 2>&1 | tail -1); echo "   data before: $D0"

loader() {   # in-cluster load through the Service; prints ok/fail counts at the end
  $K delete pod loader --ignore-not-found >/dev/null 2>&1
  $K run loader --image=$IMG:v1 --image-pull-policy=Never --restart=Never --command -- python -c "
import time, urllib.request
ok=fail=0; end=time.time()+$1; errs={}
while time.time()<end:
  for p in ('/healthz','/readyz','/v1/health'):
    try: urllib.request.urlopen('http://brain-api:8080'+p, timeout=2).read(); ok+=1
    except Exception as e: fail+=1; errs[type(e).__name__]=errs.get(type(e).__name__,0)+1
  time.sleep(0.05)
print('LOAD ok=%d fail=%d %s'%(ok,fail,errs))" >/dev/null; sleep 4; }
loadres() { $K wait --for=jsonpath='{.status.phase}'=Succeeded pod/loader --timeout=300s >/dev/null; $K logs loader | tail -1; }

step "upgrade v1 -> v2 under load"
loader 150
$H upgrade brain shared/deploy/helm/charts/brain $VALS --set image.tag=v2 --wait --timeout 5m >$OUT/upgrade.log 2>&1; rc=$?
$K logs job/brain-migrate >$OUT/migrate-v2.log 2>&1
L=$(loadres); pf; startpf
B=$(curl -s $BRAIN_API/healthz)
rec upgrade $([ $rc = 0 ] && echo "$B" | grep -q '"v2"' && echo true || echo false) "migrate: $(tail -1 $OUT/migrate-v2.log) | $L | $B"
T core/tests/api/smoke.py
for t in core/tests/api/records/test_flow.py core/tests/api/server/test_account.py core/tests/api/server/test_landing.py; do T $t; done
$K delete job verify-v2 --ignore-not-found >/dev/null; $K create job verify-v2 --from=cronjob/brain-verify >/dev/null
$K wait --for=condition=complete job/verify-v2 --timeout=120s >/dev/null; rc=$?
$K logs job/verify-v2 >$OUT/verify-v2.log; rec verify-v2 $([ $rc = 0 ] && echo true || echo false) "$(tr '\n' ' ' <$OUT/verify-v2.log)"
SQ=$($K exec $PGP -- psql -U postgres -d state -Atc "SELECT string_agg(seq||':'||sql_sha||':'||compat_min, ' ' ORDER BY seq) FROM brain_deploy.schema_version; SELECT position('7005' in prosrc)>0 FROM pg_proc WHERE proname='cgrant_keep'; SELECT count(*) FROM pg_proc WHERE proname IN ('core_erase_self','core_join','core_walk_step','core_claim','core_stream_mark'); SELECT position('fast pass' in prosrc)>0 FROM pg_proc WHERE proname='core_search'" | tr '\n' ' ')
rec schema-steps $(echo "$SQ" | grep -q " t 5 t" && echo true || echo false) "recorded: $SQ (t = cgrant_keep carries the 7005 lock; then the count of the 5 new functions of step 2; t = core_search is step 3s merge)"

step "forward-only: a database ahead of the image is refused"
$K exec $PGP -- psql -U postgres -d state -qc "INSERT INTO brain_deploy.schema_version(seq,sql_sha,build) VALUES (99,'x','test-ahead')"
$K delete pod fwd --ignore-not-found >/dev/null 2>&1
$K run fwd --image=$IMG:v1 --image-pull-policy=Never --restart=Never --overrides='{"spec":{"containers":[{"name":"fwd","image":"'$IMG':v1","imagePullPolicy":"Never","args":["migrate"],"env":[{"name":"MIGRATE_DSN","valueFrom":{"secretKeyRef":{"name":"brain-migrate","key":"dsn"}}}]}]}}' >/dev/null
sleep 2; $K wait --for=jsonpath='{.status.phase}'=Failed pod/fwd --timeout=90s >/dev/null; FW=$($K logs fwd | tail -1)
$K exec $PGP -- psql -U postgres -d state -qc "DELETE FROM brain_deploy.schema_version WHERE seq=99"; $K delete pod fwd >/dev/null
echo "$FW" | grep -q "no downgrade" && rec forward-only true "$FW" || rec forward-only false "$FW"

step "rollback v2 -> v1 under load"
loader 120
$H rollback brain 1 --wait --timeout 5m >$OUT/rollback.log 2>&1; rc=$?
L=$(loadres); pf; startpf
B=$(curl -s $BRAIN_API/healthz); D1=$(datasig 2>&1 | tail -1)
rec rollback $([ $rc = 0 ] && echo "$B" | grep -q '"v1"' && [ "$D0" = "$D1" ] && echo true || echo false) "$L | $B | data before=[$D0] after=[$D1]"
T core/tests/api/smoke.py
pf

echo "{\"at\":\"$(date -u +%FT%TZ)\",\"steps\":[$(IFS=,; echo "${STEPS[*]}")]}" >$OUT/chart.json
echo "== done: $(grep -o '"ok":true' $OUT/chart.json | wc -l) ok, $(grep -o '"ok":false' $OUT/chart.json | wc -l) failed -> $OUT/chart.json"
