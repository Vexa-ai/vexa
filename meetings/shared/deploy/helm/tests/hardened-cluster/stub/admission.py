"""Stand-in for the cluster's admission control: does to a pod what OpenShift's restricted-v2 SCC does."""
import base64
import json
import os
import sys


def scc_admit(pod: dict):
    """restricted-v2 (OpenShift 4.11+): refuse what it refuses, then inject what it injects.

    The namespace's uid range starts at SCC_UID (random per profile run, like OpenShift's
    openshift.io/sa.scc.uid-range annotation) and is 10000 wide. Containers named in SCC_RO get a
    read-only root filesystem: the containers the chart itself renders read-only."""
    uid = int(os.environ["SCC_UID"])
    ro = {c for c in os.environ.get("SCC_RO", "").split(",") if c}
    spec = pod["spec"]
    psc = dict(spec.get("securityContext") or {})
    problems = []
    for key in ("hostNetwork", "hostPID", "hostIPC"):
        if spec.get(key):
            problems.append(f"{key} is not allowed")
    for v in spec.get("volumes") or []:
        if "hostPath" in v:
            problems.append(f"volume {v['name']}: hostPath is not allowed")
    def in_range(u):
        return u is None or uid <= int(u) < uid + 10000
    if not in_range(psc.get("runAsUser")):
        problems.append(f"pod runAsUser {psc.get('runAsUser')} is outside the range [{uid}, {uid + 9999}]")
    if psc.get("fsGroup") is not None and not in_range(psc.get("fsGroup")):
        problems.append(f"fsGroup {psc.get('fsGroup')} is outside the range [{uid}, {uid + 9999}]")
    seccomp = (psc.get("seccompProfile") or {}).get("type")
    if seccomp not in (None, "RuntimeDefault"):
        problems.append(f"pod seccomp {seccomp} is not allowed (runtime/default only)")
    patch = []
    groups = [("containers", c) for c in spec.get("containers") or []] + \
             [("initContainers", c) for c in spec.get("initContainers") or []]
    idx = {"containers": 0, "initContainers": 0}
    for kind, c in groups:
        i = idx[kind]
        idx[kind] += 1
        sc = dict(c.get("securityContext") or {})
        name = c.get("name")
        if sc.get("privileged"):
            problems.append(f"container {name}: privileged is not allowed")
        if sc.get("allowPrivilegeEscalation") is True:
            problems.append(f"container {name}: allowPrivilegeEscalation true is not allowed")
        added = [a for a in ((sc.get("capabilities") or {}).get("add") or []) if a != "NET_BIND_SERVICE"]
        if added:
            problems.append(f"container {name}: capabilities {added} may not be added")
        if not in_range(sc.get("runAsUser")):
            problems.append(f"container {name}: runAsUser {sc.get('runAsUser')} is outside the range "
                            f"[{uid}, {uid + 9999}]")
        cseccomp = (sc.get("seccompProfile") or {}).get("type")
        if cseccomp not in (None, "RuntimeDefault"):
            problems.append(f"container {name}: seccomp {cseccomp} is not allowed (runtime/default only)")
        sc.setdefault("runAsUser", uid)
        sc["runAsNonRoot"] = True
        sc["allowPrivilegeEscalation"] = False
        caps = dict(sc.get("capabilities") or {})
        caps["drop"] = ["ALL"]
        sc["capabilities"] = caps
        if name in ro:
            sc["readOnlyRootFilesystem"] = True
        patch.append({"op": "add", "path": f"/spec/{kind}/{i}/securityContext", "value": sc})
    if problems:
        return False, "unable to validate against restricted-v2: " + "; ".join(problems), None
    psc.setdefault("fsGroup", uid)
    psc["runAsNonRoot"] = True
    psc["seccompProfile"] = {"type": "RuntimeDefault"}
    patch.insert(0, {"op": "add", "path": "/spec/securityContext", "value": psc})
    return True, f"uid {uid}", patch


class Admission:
    def get_scc(self):
        self.send(200, {"ok": True})

    def post_scc(self):
        review = json.loads(self.body())
        req = review["request"]
        allowed, message, patch = scc_admit(req["object"])
        resp = {"uid": req["uid"], "allowed": allowed}
        if not allowed:
            resp["status"] = {"code": 403, "message": message}
        elif patch:
            resp["patchType"] = "JSONPatch"
            resp["patch"] = base64.b64encode(json.dumps(patch).encode()).decode()
        print("[scc] %s %s/%s %s" % ("ADMIT" if allowed else "DENY", req.get("namespace"),
                                     req["object"].get("metadata", {}).get("name") or
                                     req["object"].get("metadata", {}).get("generateName"), message))
        sys.stdout.flush()
        self.send(200, {"apiVersion": "admission.k8s.io/v1", "kind": "AdmissionReview", "response": resp})
