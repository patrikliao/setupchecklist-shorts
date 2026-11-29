"""Schedule Shorts on TikTok, Instagram and Facebook through Buffer.

Reads schedule.json, and for every entry due within LOOKAHEAD_DAYS that hasn't
been sent yet, creates a scheduled Buffer post on each platform. Videos are
served from this repo's GitHub Pages site, which Buffer fetches at publish time.
Progress is kept in posted.json so nothing is ever scheduled twice.

Env: BUFFER_API_KEY (repo secret), PAGES_BASE (e.g. https://patrikliao.github.io/setupchecklist-shorts)
"""
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

API = "https://api.buffer.com"
ROOT = Path(__file__).parent
LOOKAHEAD_DAYS = int(os.environ.get("LOOKAHEAD_DAYS", "8"))  # free plan: max 10 queued per channel
MIN_LEAD = timedelta(minutes=20)  # don't schedule something due too soon to fetch reliably
KEY = os.environ.get("BUFFER_API_KEY", "")
BASE = os.environ.get("PAGES_BASE", "").rstrip("/")
DRY = "--dry-run" in sys.argv

MUTATION = """
mutation CreatePost($input: CreatePostInput!) {
  createPost(input: $input) {
    ... on PostActionSuccess { post { id dueAt } }
    ... on MutationError { message }
  }
}"""


def gql(query, variables=None):
    req = urllib.request.Request(
        API, data=json.dumps({"query": query, "variables": variables or {}}).encode(),
        headers={"Authorization": f"Bearer {KEY}", "Content-Type": "application/json",
                 "User-Agent": "setupchecklist-shorts"})
    with urllib.request.urlopen(req, timeout=60) as r:
        out = json.load(r)
    if out.get("errors"):
        raise RuntimeError(json.dumps(out["errors"])[:800])
    return out["data"]


def channels():
    orgs = gql("{ account { organizations { id name } } }")["account"]["organizations"]
    found = {}
    for o in orgs:
        q = "query($i: ChannelsInput!) { channels(input: $i) { id name service } }"
        for c in gql(q, {"i": {"organizationId": o["id"]}})["channels"]:
            found.setdefault(c["service"].lower(), c)
    return found


def reachable(url):
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "setupchecklist-shorts"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status == 200
    except Exception:
        return False


def metadata(service, e):
    if service == "instagram":
        return {"instagram": {"type": "reel", "shouldShareToFeed": True, "isAiGenerated": True}}
    if service == "facebook":
        return {"facebook": {"type": "reel"}}
    if service == "tiktok":
        return {"tiktok": {"title": e["title"][:90], "isAiGenerated": True}}
    return None


def find_delete():
    """Find Buffer's delete-post mutation and its id argument from the schema."""
    q = """{ __schema { mutationType { fields { name args { name type { name kind
            ofType { name kind inputFields { name } ofType { name kind inputFields { name } } } inputFields { name } } } } } } }"""
    fields = gql(q)["__schema"]["mutationType"]["fields"]
    cands = [f for f in fields if f["name"].lower() in ("deletepost", "deleteposts", "removepost")]
    if not cands:
        raise RuntimeError("no delete mutation; available: " + ", ".join(f["name"] for f in fields))
    f = cands[0]
    a = f["args"][0]
    t = a["type"]
    while t.get("ofType") and t["kind"] in ("NON_NULL", "LIST"):
        t = t["ofType"]
    return f["name"], a["name"], t.get("name"), [x["name"] for x in (t.get("inputFields") or [])]


def requeue(state):
    """Delete every post this tool scheduled (still queued), so it can be re-created at new times."""
    name, arg, tname, ifields = find_delete()
    print("delete mutation:", name, arg, tname, ifields)
    for eid, per in list(state.items()):
        for service, pid in list(per.items()):
            if pid in ("missed",):
                continue
            if ifields:
                key = "id" if "id" in ifields else ("postId" if "postId" in ifields else ifields[0])
                var, vtype = {key: pid}, f"{tname}!"
            else:
                var, vtype = pid, f"{tname}!"
            q = f"mutation($v: {vtype}) {{ {name}({arg}: $v) {{ __typename }} }}"
            try:
                gql(q, {"v": var})
                print(f"deleted {eid} {service} {pid}")
                del per[service]
            except Exception as ex:
                print(f"could not delete {eid} {service}: {ex}")
        if not per:
            del state[eid]


def main():
    sched = json.loads((ROOT / "schedule.json").read_text())
    state_p = ROOT / "posted.json"
    state = json.loads(state_p.read_text()) if state_p.exists() else {}
    now = datetime.now(timezone.utc)
    horizon = now + timedelta(days=LOOKAHEAD_DAYS)

    flag = ROOT / "REQUEUE"
    if flag.exists() and not DRY:
        requeue(state)
        state_p.write_text(json.dumps(state, indent=2) + "\n")
        flag.unlink()

    chans = {} if DRY else channels()
    if not DRY:
        print("Buffer channels:", {k: v["name"] for k, v in chans.items()})

    made = 0
    for e in sched["posts"]:
        due = datetime.fromisoformat(e["due"]).astimezone(timezone.utc)
        if due > horizon:
            continue
        url = f"{BASE}/{e['file']}"
        for service in e.get("platforms", sched["platforms"]):
            if state.get(e["id"], {}).get(service):
                continue
            if due < now + MIN_LEAD:
                print(f"skip {e['id']} {service}: due time has passed")
                state.setdefault(e["id"], {})[service] = "missed"
                continue
            if service not in chans and not DRY:
                print(f"skip {e['id']} {service}: channel not connected in Buffer")
                continue
            caption = e["caption"]
            if DRY:
                print(f"[dry] {due.isoformat()} {service:9} {url}\n      {caption[:80]}...")
                continue
            if not reachable(url):
                print(f"wait {e['id']}: {url} not live yet (Pages still deploying?)")
                break
            inp = {"channelId": chans[service]["id"], "text": caption, "schedulingType": "automatic",
                   "mode": "customScheduled", "dueAt": due.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                   "assets": [{"video": {"url": url, "metadata": {"thumbnailOffset": 1500}}}]}
            md = metadata(service, e)
            if md:
                inp["metadata"] = md
            res = gql(MUTATION, {"input": inp})["createPost"]
            if "post" in res:
                state.setdefault(e["id"], {})[service] = res["post"]["id"]
                made += 1
                print(f"ok   {e['id']} {service} -> {res['post']['id']} at {res['post']['dueAt']}")
            else:
                print(f"FAIL {e['id']} {service}: {res.get('message')}")
            state_p.write_text(json.dumps(state, indent=2) + "\n")
    print(f"done: {made} new post(s) scheduled")


if __name__ == "__main__":
    main()
