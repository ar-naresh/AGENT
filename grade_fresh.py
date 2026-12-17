"""Score isolated JS outputs with quickjs-ng. No host functions are attached."""
import sys, json
from pathlib import Path
import fresh
sys.path.insert(0,str(Path("../.trial-libs").resolve()))
import quickjs
tests={
"streaks":[("days",[[[10,True],[2,True],[-1,True],[2,False]]],[-1,10]),("longest",[[[8,True],[7,True],[-2,True],[-1,True]]],[-2,2]),("longest",[[[0,True],[0,False]]],[None,0]),("longest",[[[8,True],[9,True],[9,True],[7,True],[1,True]]],[7,3])],
"routes":[("choose",["/ab/c",[["/a","bad"],["/","root"]]],"root"),("choose",["/x/y",[["/x","a"],["/x","b"],["/","c"]]],"b"),("group",[["/x","/X","/x/q","/"],[["/x","__proto__"]]],[["__proto__",2],[None,2]]),("group",[["/","/ab/c","/abc","/ab"],[["/",""],["/ab","null"]]],[["",2],["null",2]])],
"ledger":[("delta",[[[7,"b",30],[1,"b",3],[7,"b",15],[0,"a",7]]],[["a",0],["b",12]]),
("delta",[[[2,"__proto__",8],[0,"__proto__",9],[1,"10",5],[1,"2",6]]],[["10",0],["2",0],["__proto__",-1]]),
("summarize",[[[1,"X",9],[2,"X",2],[0,"Y",1],[9,"Y",6],[3,"z",4]]],[5,7,1]),("summarize",[[]],[0,0,0])],
"bands":[("carve",[12,[[3,8],[4,6],[-2,1],[8,9],[12,30],[2,2],[11,10]]],[[1,3],[9,12]]),("place",[1000000000,[[0,2],[5,9]],4],9),("place",[3,[],0],-1),("carve",[9,[[0,8],[1,9]]],[])],
"tickets":[("collapse",[[["a",2,1,True],["a",1,2,False]]],[]),
("collapse",[[["x",1,2,True],["y",1,3,False],["x",1,5,False]]],[["x",1,5,False],["y",1,3,False]]),
("dispatch",[[["__proto__",1,5,False],["z",1,3,False],["a",1,5,False],["z",2,9,False]],3],["z","__proto__","a"]),
("dispatch",[[["a",1,1,False],["b",1,1,False]],-1],[])],
"meter":[("units",[[[2,20],[1,90],[2,10],[3,2]],100],112),
("units",[[[1,40],[1,50]],100],0),("invoice",[[[[0,0],[1,11]],[[0,99],[1,0]],[]],100,1,3],3),
("invoice",[[[[1,0],[2,21]],[[1,1],[2,2]]],100,0,2],8)],
"scanner":[("splitRow",["|a||"],["","a","",""]),("splitRow",["a\\|b|c\\\\|z\\"],["a|b","c\\","z\\"]),
("collect",[["a|b","a|c","|bad","x|","a|b|c","a\\|b|ok"]],[["a",["b","c"]],["x",[""]],["a|b",["ok"]]]),
("collect",[["__proto__|ok","  | a","1|2"]],[["__proto__",["ok"]],["  ",[" a"]],["1",["2"]]])],
"telemetry":[("decode",["+002min"],120000),("decode",["1s\n"],None),("decode",["-12ms"],-12),
("ingest",[["0s","-1min","+2s"," 2ms","1.5s","4MS","5ms","1"]],[-57995,[3,4,5,7]])]}
tests.update({
"leases":[("mergeSlots",[[[5,9],[1,3],[3,5],[6,7],[9,8]]],[[1,9]]),("freeSlots",[[[-5,3],[6,18]],1,10],[[3,6]]),("freeSlots",[[[4,5],[8,9]],1,6],[[1,4],[5,6]]),("freeSlots",[[],3,2],[])],
"ledger":[("settle",[[["1","a",5],["2","a",3],["1","a",0]]],[["1",0],["2",3]]),("settle",[[["__proto__","x",2],["__proto__","y",-4]]],[["__proto__",-2]]),("leaders",[[["z","a",3],["a","b",3],["x","x",4],["y","y",-1]],2],[["x",4],["z",3]]),("leaders",[[["b","a",3],["d","a",5]],-1],[])]})
def check(src,case):
    name,args,expected=case
    ctx=quickjs.Context()
    ctx.set_memory_limit(8*1024*1024)
    ctx.set_time_limit(0.15)
    try:
        ctx.eval(src)
        raw=ctx.eval("(()=>{const a="+json.dumps(args)+";return JSON.stringify(["+name+"(...a),a])})()")
        return json.loads(raw)==[expected,args]
    except Exception:
        return False
def grade(d):
    metrics=json.loads((d/"metrics.json").read_text(encoding="utf8"))
    u=metrics.get("usage",{})
    tokens=u.get("input_tokens",u.get("input",0))+u.get("output_tokens",u.get("output",0))
    full=bool(tokens) and u.get("reported")==u.get("calls")
    passed=0
    if (d/"outputs.json").exists() and metrics.get("scoped"):
        files=json.loads((d/"outputs.json").read_text(encoding="utf8"))
        src="\n;\n".join(files[k] for k in fresh.challenges.tasks[d.name][2])
        passed=sum(check(src,t) for t in tests[d.name])
    return dict(agent=d.parent.name,task=d.name,passed=passed,seconds=metrics["seconds"],status=metrics["status"],tokens=tokens,complete=full,routes=metrics.get("routes",[]))
if __name__=="__main__":
    for root in sys.argv[1:]:
        rows=[grade(p.parent) for p in sorted(Path(root).glob("*/*/metrics.json"))]
        for row in rows: print(*row.values())
        (Path(root)/"scores.json").write_text(json.dumps(rows,indent=2),encoding="utf8")
