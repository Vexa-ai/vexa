#!/bin/bash
# shared/deploy/proofs/ops.sh · operations on the deployed core in the proof cluster (run shared/deploy/proofs/chart.sh first). Re-runnable, one command each:
#   shared/deploy/proofs/ops.sh images       build ops-a (this tree) and ops-b (one step more, shared/deploy/proofs/test/step.sql, PROOF ONLY), load, move to ops-a
#   shared/deploy/proofs/ops.sh backup       pg_dump -Fc of `state` -> restore into a FRESH Postgres (brain-pgr) -> equal: row counts per table,
#                              every core_*_check = 0 on the copy, seed loader reports 0 changed against an API on the copy
#   shared/deploy/proofs/ops.sh upgrade      helm upgrade ops-a -> ops-b (migrate applies the step) under a read+write load: failed requests, lost writes
#   shared/deploy/proofs/ops.sh rollback     helm rollback to ops-a under load; the database stays at ops-b's step (forward-only, compat_min 1)
#   shared/deploy/proofs/ops.sh restart      force-kill one brain-api pod mid-load: nothing confirmed lost, nothing done twice
#   shared/deploy/proofs/ops.sh fault        plant one wrong row in closure, cgrant, search_idx as the owner; verify job fails naming them; repair; verify passes
#   shared/deploy/proofs/ops.sh all          all of the above in order
# Results: results/deploy/ops-*.log and results/deploy/ops.json (appended per step).
set -uo pipefail
cd "$(dirname "$0")/../../.."
export KUBECONFIG=${KUBECONFIG:-$HOME/.kube/config}
CL=core-state-1120-k8s; K="kubectl --context kind-$CL"; H="helm --kube-context kind-$CL"; IMG=brain-core-state-1120
OUT=results/deploy; PY=.venv/bin/python; KEYS=$OUT/keys; SEQ=$(tail -1 core/sql/steps/ledger | cut -d' ' -f1)
rec() { echo "{\"at\":\"$(date -u +%FT%TZ)\",\"step\":\"$1\",\"ok\":$2,\"note\":$(printf '%s' "$3" | $PY -c 'import json,sys;print(json.dumps(sys.stdin.read()))')}" >>$OUT/ops.json
        echo "   -> $1: $([ $2 = true ] && echo OK || echo FAIL) $3"; }
PGP() { $K get pod -l app=${1:-brain-pg} -o name | head -1; }
PSQL() { local pod=$(PGP $1); shift; $K exec -i $pod -- psql -U postgres -X -q -At -v ON_ERROR_STOP=1 "$@"; }
VALS="--set image.repository=$IMG --set secrets.appDsn.name=brain-app --set secrets.migrateDsn.name=brain-migrate --set secrets.signerPub.name=brain-signer --set secrets.cursorKey.name=brain-cursor \
 --set devMockSignin.enabled=true --set devMockSignin.signerKey.name=brain-dev --set migrate.bootstrapFixture=true \
 --set api.panelOrigin=http://localhost:18740 --set devMockSignin.webappOrigin=http://localhost:18741"
counts() { PSQL "$1" -d state -c "SELECT string_agg(t||'='||n, ' ' ORDER BY t) FROM (SELECT relname t, (xpath('/row/c/text()', query_to_xml(format('SELECT count(*) c FROM %I.%I', schemaname, relname), false, true, '')))[1]::text n FROM pg_stat_user_tables WHERE schemaname IN ('public','brain_deploy') AND relname NOT LIKE 'link\_%') x"; }
checks() { PSQL "$1" -d state -c "SELECT string_agg(p.proname||'='||(xpath('/row/c/text()', query_to_xml(format('SELECT %I() c', p.proname), false, true, '')))[1]::text, ' ' ORDER BY 1) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public' AND p.proname ~ '^core_[a-z_]*check\$' AND p.pronargs=0"; }

# in-cluster loader pod (our image, the stand-in signer mounted): load for $1 s with tag $2
loader_start() {
  $K delete pod loader --ignore-not-found --wait >/dev/null 2>&1
  $K run loader --image=$IMG:ops-a --image-pull-policy=Never --restart=Never --overrides='{"spec":{"containers":[{"name":"loader","image":"'$IMG':ops-a","imagePullPolicy":"Never","command":["python","/app/shared/deploy/proofs/loadloop.py","'$1'","'$2'"],"env":[{"name":"BRAIN_API","value":"http://brain-api:8080"},{"name":"BRAIN_SIGNER_KEY","value":"/keys/dev/signer.key"}],"volumeMounts":[{"name":"dev","mountPath":"/keys/dev"}]}],"volumes":[{"name":"dev","secret":{"secretName":"brain-dev"}}]}}' >/dev/null
  $K wait --for=condition=Ready pod/loader --timeout=60s >/dev/null; sleep 5; }
loader_end() {   # -> summary line; checks every confirmed id is present exactly once with exactly one probe fact
  $K wait --for=jsonpath='{.status.phase}'=Succeeded pod/loader --timeout=600s >/dev/null
  $K logs loader | tail -1 >$OUT/ops-load-$1.json
  ids=$($PY -c "import json;print(','.join(\"'%s'\"%i for i in json.load(open('$OUT/ops-load-$1.json'))['confirmed']))")
  n=$($PY -c "import json;print(len(json.load(open('$OUT/ops-load-$1.json'))['confirmed']))")
  have=$(PSQL brain-pg -d state -c "SELECT count(*) FROM node WHERE id IN ($ids)")
  twice=$(PSQL brain-pg -d state -c "SELECT count(*) FROM (SELECT n.id FROM node n LEFT JOIN fact f ON f.node = n.id AND f.source = 'loadloop:$1' WHERE n.id IN ($ids) GROUP BY n.id HAVING count(f.id) <> 1) x")
  $PY - $OUT/ops-load-$1.json $n $have $twice <<'PYX'
import json,sys; r=json.load(open(sys.argv[1])); n,h,t=map(int,sys.argv[2:])
print("reads ok=%d fail=%d | writes confirmed=%d (409-confirmed retries %d) failed attempts=%d gave_up=%d | present=%d lost=%d not-exactly-once=%d | errors %s"
      % (r["reads_ok"], r["reads_fail"], n, r["retries_409_confirmed"], r["write_attempts_fail"], r["gave_up"], h, n-h, t, r["errors"]))
PYX
}

do_images() {
  for v in ops-a ops-b; do
    arg=; [ $v = ops-b ] && arg="--build-arg TEST_STEP=1"
    docker build -q --memory 2g -f core/Dockerfile --build-arg BRAIN_BUILD=$v $arg -t $IMG:$v . >$OUT/ops-build-$v.log 2>&1 || { cat $OUT/ops-build-$v.log; exit 1; }
    kind load docker-image $IMG:$v --name $CL >/dev/null
  done
  $H upgrade brain shared/deploy/helm/charts/brain $VALS --set image.tag=ops-a --wait --timeout 5m >$OUT/ops-to-a.log 2>&1; rc=$?
  rec images $([ $rc = 0 ] && echo true || echo false) "ops-a at step $SEQ serving: $($K logs job/brain-migrate 2>&1 | tail -1)"
}

do_backup() {
  F=$OUT/ops-state.dump
  PSQL brain-pg -c "SELECT 1" >/dev/null
  $K exec $(PGP) -- pg_dump -U postgres -Fc state >$F || { rec backup false "pg_dump failed"; return; }
  ROLES=$($K exec $(PGP) -- pg_dumpall -U postgres --roles-only | grep -E '^(CREATE|ALTER) ROLE core_(owner|rec)\b')
  # the same throwaway server under another name (brain-pgr), same passwords (Secret brain-pg)
  sed 's/brain-pg\b/brain-pgr/g; s/name: brain-pgr, key/name: brain-pg, key/g' shared/deploy/proofs/postgres-local.yaml | $K apply -f - >/dev/null
  $K rollout status deploy/brain-pgr --timeout=180s >/dev/null; sleep 3
  echo "$ROLES" | PSQL brain-pgr -d postgres >/dev/null
  $K exec -i $(PGP brain-pgr) -- pg_restore -U postgres -d state --exit-on-error <$F || { rec backup false "pg_restore failed"; return; }
  PSQL brain-pgr -c "ALTER DATABASE state OWNER TO core_owner" >/dev/null
  A=$(counts brain-pg); B=$(counts brain-pgr); CA=$(checks brain-pg); CB=$(checks brain-pgr)
  # an API on the copy (second release, same chart) and the seed loader against it
  pw=$($K get secret brain-pg -o jsonpath='{.data.state}' | base64 -d)
  $K create secret generic brain-app-r --from-literal=dsn="host=brain-pgr dbname=state user=core_app password=$pw" --dry-run=client -o yaml | $K apply -f - >/dev/null
  pwp=$($K get secret brain-pg -o jsonpath='{.data.postgres}' | base64 -d)
  $K create secret generic brain-migrate-r --from-literal=dsn="host=brain-pgr dbname=state user=postgres password=$pwp" --dry-run=client -o yaml | $K apply -f - >/dev/null
  $H upgrade --install brain-r shared/deploy/helm/charts/brain $VALS --set image.tag=ops-a --set secrets.appDsn.name=brain-app-r --set secrets.migrateDsn.name=brain-migrate-r \
     --set api.replicas=1 --wait --timeout 5m >$OUT/ops-restore-api.log 2>&1
  # the seed loader in report-only mode (--check, writes nothing) against the source and the copy: the copy must report exactly
  # what the source reports. A drift already on the source (a test edited a seed node) is not the restore's doing; see docs/core-gaps.md.
  $K port-forward svc/brain-r-api 18750:8080 >$OUT/pfr.log 2>&1 & echo $! >$OUT/pfr.pid
  $K port-forward svc/brain-api 18760:8080 >$OUT/pfs.log 2>&1 & echo $! >$OUT/pfs.pid
  for i in $(seq 30); do curl -sf http://127.0.0.1:18750/healthz >/dev/null && curl -sf http://127.0.0.1:18760/healthz >/dev/null && break; sleep 1; done
  SS=$(BRAIN_API=http://127.0.0.1:18760 BRAIN_SIGNER_KEY=$KEYS/signer.key $PY "${PKG_SEED:?set PKG_SEED}/load.py" --check 2>&1 | sed 's/seeds @ [^:]*:/seeds:/')
  S=$(BRAIN_API=http://127.0.0.1:18750 BRAIN_SIGNER_KEY=$KEYS/signer.key $PY "${PKG_SEED:?set PKG_SEED}/load.py" --check 2>&1 | sed 's/seeds @ [^:]*:/seeds:/')
  kill $(cat $OUT/pfr.pid) $(cat $OUT/pfs.pid) 2>/dev/null
  echo "source: $A | $CA"$'\n'"copy:   $B | $CB"$'\n'"seeds on source (check): $SS"$'\n'"seeds on copy (check):   $S" >$OUT/ops-backup.log
  ok=false; [ "$A" = "$B" ] && [ -n "$A" ] && ! echo "$CB" | grep -q '=[1-9]' && [ "$S" = "$SS" ] && echo "$S" | grep -q "^seeds: 0 created, 0 changed" && ok=true
  rec backup $ok "dump $(du -h $F | cut -f1); counts equal: $([ "$A" = "$B" ] && echo yes || echo NO); copy checks: $CB; seeds copy = source: $([ "$S" = "$SS" ] && echo yes || echo NO); $(echo "$S" | tr '\n' ' ')"
  $H uninstall brain-r >/dev/null; $K delete deploy/brain-pgr svc/brain-pgr cm/brain-pgr-init secret/brain-app-r secret/brain-migrate-r >/dev/null 2>&1
}

do_upgrade() {
  loader_start 150 upgrade
  $H upgrade brain shared/deploy/helm/charts/brain $VALS --set image.tag=ops-b --wait --timeout 5m >$OUT/ops-upgrade.log 2>&1; rc=$?
  M=$($K logs job/brain-migrate 2>&1 | tail -2 | tr '\n' ' ')
  L=$(loader_end upgrade); R=$($K exec deploy/brain-api -- python -c "import urllib.request;print(urllib.request.urlopen('http://127.0.0.1:8080/readyz').read().decode())")
  ok=false; [ $rc = 0 ] && echo "$L" | grep -q "lost=0 not-exactly-once=0" && echo "$R" | grep -q "\"schema\": $((SEQ+1))[,}]" && ok=true
  rec upgrade $ok "migrate: $M | $L | readyz: $R"
}

do_rollback() {
  REV=$($H history brain -o json | $PY -c "
import json,sys,subprocess
for x in reversed(json.load(sys.stdin)[:-1]):
  v=subprocess.run(['helm','--kube-context','kind-$CL','get','values','brain','--revision',str(x['revision']),'-o','json'],capture_output=True,text=True).stdout
  if json.loads(v).get('image',{}).get('tag')=='ops-a': print(x['revision']); break")
  loader_start 120 rollback
  $H rollback brain $REV --wait --timeout 5m >$OUT/ops-rollback.log 2>&1; rc=$?
  L=$(loader_end rollback); R=$($K exec deploy/brain-api -- python -c "import urllib.request;print(urllib.request.urlopen('http://127.0.0.1:8080/healthz').read().decode(), urllib.request.urlopen('http://127.0.0.1:8080/readyz').read().decode())")
  ok=false; [ $rc = 0 ] && echo "$L" | grep -q "lost=0 not-exactly-once=0" && echo "$R" | grep -q '"ops-a"' && ok=true
  rec rollback $ok "to revision $REV (ops-a, code step $SEQ) on a database at step $((SEQ+1)) | $L | $R"
}

do_restart() {
  loader_start 90 restart; sleep 15
  V=$($K get pod -l app.kubernetes.io/component=api -o name | head -1)
  $K delete $V --grace-period=0 --force >/dev/null 2>&1
  W=$($K get pod -o name | grep worker | head -1); [ -n "$W" ] && $K delete $W --grace-period=0 --force >/dev/null 2>&1
  L=$(loader_end restart)
  $K rollout status deploy/brain-api --timeout=120s >/dev/null; P=$($K get pod -l app.kubernetes.io/component=api --no-headers | wc -l)
  ok=false; echo "$L" | grep -q "lost=0 not-exactly-once=0" && echo "$L" | grep -q "gave_up=0" && ok=true
  rec restart $ok "force-killed $V (worker: ${W:-none running; it is a finished one-shot Job}) | $L | api pods after: $P"
}

verify_run() {   # -> exit code of a verify job made from the CronJob; log in $OUT/ops-verify-$1.log
  $K delete job verify-$1 --ignore-not-found >/dev/null 2>&1
  $K create job verify-$1 --from=cronjob/brain-verify >/dev/null
  $K wait --for=jsonpath='{.status.succeeded}'=1 job/verify-$1 --timeout=90s >/dev/null 2>&1 || $K wait --for=condition=failed job/verify-$1 --timeout=5s >/dev/null 2>&1
  $K logs job/verify-$1 >$OUT/ops-verify-$1.log 2>&1
  [ "$($K get job verify-$1 -o jsonpath='{.status.succeeded}')" = 1 ]; }

do_fault() {
  PSQL brain-pg -d state <<'SQL'
INSERT INTO closure (node, kind, anc, paths) SELECT a.id, 1, b.id, 1 FROM node a, node b
  WHERE a.id <> b.id AND NOT EXISTS (SELECT 1 FROM closure c WHERE c.node=a.id AND c.kind=1 AND c.anc=b.id) LIMIT 1;
INSERT INTO cgrant (src, kind, dst) SELECT a.id, 2, b.id FROM node a, node b
  WHERE a.id <> b.id AND NOT EXISTS (SELECT 1 FROM cgrant g WHERE g.src=a.id AND g.kind=2 AND g.dst=b.id) LIMIT 1;
INSERT INTO search_idx (key, term, seq, node) SELECT id, 'zzplantedfault', seq, id FROM node LIMIT 1;
SQL
  verify_run planted; rc1=$?; V1=$(tr '\n' ' ' <$OUT/ops-verify-planted.log)
  RP=$(PSQL brain-pg -d state -c "SELECT 'closure '||core_closure_repair()||', cgrant '||core_cgrant_repair()||', search '||core_search_repair()")
  verify_run repaired; rc2=$?; V2=$(tr '\n' ' ' <$OUT/ops-verify-repaired.log)
  ok=false; [ $rc1 != 0 ] && [ $rc2 = 0 ] && [ $(grep -c FAULT $OUT/ops-verify-planted.log) -ge 3 ] && ok=true
  rec fault $ok "planted: verify exit non-zero=$([ $rc1 != 0 ] && echo yes || echo NO): $V1| repair changed: $RP | after: $V2"
}

case "${1:-all}" in
  images) do_images;; backup) do_backup;; upgrade) do_upgrade;; rollback) do_rollback;; restart) do_restart;; fault) do_fault;;
  all) do_images; do_backup; do_upgrade; do_rollback; do_restart; do_fault;;
  *) sed -n 2,12p "$0";;
esac
