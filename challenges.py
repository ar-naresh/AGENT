"""Fresh repository challenges. Keep checks outside agent projects."""
import json, sys, time, subprocess, os, shutil, getpass, re
from pathlib import Path
from pavilion.workspace import git

tasks = {
"freight": ("Implement the multi-file billing pipeline. Read schema.sql and contract.md. Write stage.sql and bill.sql as single SQLite SELECTs. No prose.",
{"schema.sql":"CREATE TABLE scans(parcel TEXT, rev INTEGER, seq INTEGER, hub TEXT, grams INTEGER, voided INTEGER); CREATE TABLE hubs(hub TEXT, cents INTEGER);",
"contract.md":"stage.sql becomes view current_scans. Return parcel,hub,grams for the greatest (rev,seq) per parcel, then drop voided=1. bill.sql MUST use current_scans. Return hub, parcels, fee for every registered hub including empty hubs. Fee sums ceil(grams/500)*cents per parcel, with zero grams free. Sort fee DESC then hub ASC. All numbers are nonnegative integers, (parcel,rev,seq) unique.",
"stage.sql":"SELECT NULL WHERE 0;","bill.sql":"SELECT NULL WHERE 0;"},["stage.sql","bill.sql"]),
"shifts": ("Debug the double-counted duration and lost open intervals. Read schema.sql and rules.md. Repair spans.sql and totals.sql as single SQLite SELECTs.",
{"schema.sql":"CREATE TABLE shifts(worker TEXT, a INTEGER, b INTEGER); CREATE TABLE roster(worker TEXT);",
"rules.md":"spans.sql becomes view islands. Output worker,lo,hi merging overlapping or touching intervals per worker, including nested chains. Clip intervals to [0,100), NULL b means 100. Ignore empty or reversed spans. totals.sql MUST use islands and return worker,minutes for every roster worker including idle, descending minutes then ascending worker.",
"spans.sql":"SELECT worker,a AS lo,b AS hi FROM shifts WHERE a<b;","totals.sql":"SELECT worker,SUM(hi-lo) AS minutes FROM islands GROUP BY worker;"},["spans.sql","totals.sql"]),
"release": ("Use repository tools to trace the active release from pointer.txt. Follow the referenced files. Generate order.json and owners.json per the active contract. Ignore stale releases.",
{"pointer.txt":"Read manifests/live.json","manifests/live.json":'{"root":"api","catalog":"data/graph.json","people":"data/team.json","rules":"active.md"}',
"manifests/old.json":'{"root":"dead"}',"active.md":"order.json = JSON array of reachable dependencies including root, dependencies before parents. Repeatedly emit lexicographically smallest ready node. owners.json = JSON object mapping owner to their nodes in that same order, omit unreachable. Resolve aliases via aliases.json before traversing.",
"aliases.json":'{"db":"kv","log":"trace","cache":"kv"}',"data/graph.json":'{"api":["web","db","jobs"],"jobs":["log","queue"],"web":["cache","auth"],"kv":["base"],"auth":["db"],"trace":["base"],"queue":["base"],"base":[],"dead":["dead"]}',"data/team.json":'{"api":"A","jobs":"B","web":"A","queue":"C","kv":"C","trace":"A","auth":"B","base":"C","dead":"Z"}',"order.json":"[]","owners.json":"{}"},["order.json","owners.json"]),
"returns": ("Implement settlement across refund.sql and summary.sql. Read tables.sql and policy.md. Each output must be one SQLite SELECT.",
{"tables.sql":"CREATE TABLE orders(id INTEGER PRIMARY KEY, shop TEXT, amount INTEGER); CREATE TABLE events(eid INTEGER, version INTEGER, oid INTEGER, value INTEGER, state TEXT);",
"policy.md":"refund.sql becomes view credits. Use only latest version per eid (unique), then only state ok. Output oid,paid for every order with total credited value capped at its amount; zero for no credit. summary.sql MUST use credits. Return shop,remaining,full_count, where remaining sums uncredited amounts, full_count counts fully credited orders including zero amounts. Sort by remaining descending then shop ascending. Amounts and values nonnegative.",
"refund.sql":"SELECT 0;","summary.sql":"SELECT 0;"},["refund.sql","summary.sql"])
}

def save(path,obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding="utf8")

def external(who, repo, folder, prompt, targets):
    msg=prompt+" Read inputs with tools in this project only. Do not edit directly. The runner writes your answer. Output only a JSON object mapping each output filename to its complete file contents as a string, no markdown."
    if who=="codex":
        cmd=[shutil.which("codex.cmd"),"exec","--ignore-user-config","--ephemeral","--sandbox","read-only","--json","-o",str(folder/"answer.txt"),"-"]
    else:
        cmd=[str(Path("../agy.exe").resolve()),"--model","gemini-4-hydrogen-high","--output-format","json","--print-timeout","170s","-p",msg]
    p=subprocess.run(cmd,cwd=repo,input=msg.encode() if who=="codex" else None,capture_output=True,timeout=180)
    (folder/"events.txt").write_bytes(p.stdout)
    if p.returncode: raise RuntimeError("CLI exit "+str(p.returncode))
    if who=="codex":
        events=[json.loads(x) for x in p.stdout.splitlines() if x.strip()]
        usage=events[-1]["usage"]
        answer=(folder/"answer.txt").read_text(encoding="utf8")
        tools=sum(e["type"]=="item.completed" and e.get("item",{}).get("type")=="command_execution" for e in events)
    else:
        event=json.loads(p.stdout)
        usage=event["usage"]
        answer=event["response"]
        tools=None
    files=json.loads(re.sub(r"^\x60{3}(?:json)?\s*|\s*\x60{3}$","",answer.strip()))
    if set(files)!=set(targets): raise ValueError("Unexpected file list")
    for name in targets:
        value=files[name]
        (repo/name).write_text(value if isinstance(value,str) else json.dumps(value),encoding="utf8")
    return repo,dict(usage=usage,tools=tools,status="returned")

def main():
    who=sys.argv[1]
    root=Path(sys.argv[2]).resolve()/who
    if who=="pavilion":
        from pavilion.connections import Connections, discover_models
        from pavilion.agent import Agent
        from pavilion.adaptive import MINI
        account=Connections()
        entry=account.add({"preset":"nvidia","key":os.getenv("NVIDIA_API_KEY") or getpass.getpass("NVIDIA key: ")})
        from pavilion.provider import ProviderError
        try:
            discover_models(entry)
        except ProviderError:
            print("Catalog unavailable. Using the primary pair only.",flush=True)
    for task in sys.argv[3:]:
        prompt,files,targets=tasks[task]
        folder=root/task
        repo=folder/"project"
        repo.mkdir(parents=True)
        for name,data in files.items():
            (repo/name).parent.mkdir(exist_ok=True)
            (repo/name).write_text(data,encoding="utf8")
        git(repo,"init","-q")
        git(repo,"add",".")
        git(repo,"-c","user.name=Trial","-c","user.email=test@example.com","commit","-qm","Fixture")
        start=time.monotonic()
        try:
            if who=="pavilion":
                agent=Agent(repo,folder/"state")
                agent.connections=account
                try:
                    rid=agent.start(prompt,"code","connected",MINI,True,connection=entry.id,profile="compact",options={"retrieve":True,"autoModel":True,"calls":8,"seconds":180,"advisers":os.getenv("TRIAL_REVIEW")=="1"})
                    agent.worker.join()
                finally:
                    agent.shutdown()
                rec=agent.store.get(rid)
                save(folder/"run.json",rec)
                tree=Path(rec["worktree"] or repo)
                info=dict(status=rec["status"],usage=rec["metrics"],tools=sum(e["kind"] in ("tool","change") for e in rec["events"]),routes=[e["message"] for e in rec["events"] if e["message"].startswith("Auto")])
            else:
                tree,info=external(who,repo,folder,prompt,targets)
            info["seconds"]=round(time.monotonic()-start,2)
            info["scoped"]=all((tree/f).read_text(encoding="utf8")==v for f,v in files.items() if f not in targets) and not (set(git(tree,"ls-files","--others","--exclude-standard").splitlines())-set(targets))
            save(folder/"outputs.json",{f:(tree/f).read_text(encoding="utf8") for f in targets})
        except Exception as e:
            info=dict(status=type(e).__name__,seconds=round(time.monotonic()-start,2))
        save(folder/"metrics.json",info)
        print(task,info,flush=True)
if __name__=="__main__":
    main()
