"""Offline hidden checks for challenges.py. No generated shell or Python execution."""
import json, sqlite3, sys, re
from pathlib import Path
from challenges import tasks
from contextlib import closing

cases={
"freight":("current_scans",[
("INSERT INTO hubs VALUES('Z',3),('A',5),('B',2);",[],[("A",0,0),("B",0,0),("Z",0,0)]),
("""INSERT INTO hubs VALUES('X',4),('Y',2),('Z',9);
INSERT INTO scans VALUES('a',1,9,'Y',500,0),('a',2,1,'X',501,0),('a',2,2,'X',499,0),
('b',1,1,'Y',999,0),('b',2,1,'X',999,1),('c',1,1,'Y',501,0),('d',1,1,'Y',0,0),('e',1,1,'Q',20,0);""",
[("a","X",499),("c","Y",501),("d","Y",0),("e","Q",20)],[("X",1,4),("Y",2,4),("Z",0,0)]),
("INSERT INTO hubs VALUES('P',2),('J',1);INSERT INTO scans VALUES('a',1,1,'P',1,0),('b',1,1,'P',1,0),('c',1,1,'J',1000,0);",[("a","P",1),("b","P",1),("c","J",1000)],[("P",2,4),("J",1,2)])]),
"shifts":("islands",[
("INSERT INTO roster VALUES('b'),('a');",[],[("a",0),("b",0)]),
("""INSERT INTO roster VALUES('a'),('b'),('z');
INSERT INTO shifts VALUES('a',-3,20),('a',2,5),('a',18,30),('a',30,40),('a',44,45),('b',59,NULL),('b',110,120),('z',1,-2),('z',9,9);""",
[("a",0,40),("a",44,45),("b",59,100)],[("a",41),("b",41),("z",0)]),
("INSERT INTO roster VALUES('x'),('y');INSERT INTO shifts VALUES('x',0,100),('x',0,100),('y',-5,-1),('y',50,110),('y',50,60);",[("x",0,100),("y",50,100)],[("x",100),("y",50)])]),
"returns":("credits",[
("INSERT INTO orders VALUES(1,'F',0),(2,'A',5);",[(1,0),(2,0)],[("A",5,0),("F",0,1)]),
("""INSERT INTO orders VALUES(1,'B',50),(2,'A',80),(3,'B',10),(4,'C',0);
INSERT INTO events VALUES(1,1,1,20,'ok'),(1,2,1,20,'cancel'),(2,2,2,30,'ok'),(2,1,2,5,'ok'),(3,1,3,12,'ok'),(4,1,9,88,'ok');""",
[(1,0),(2,30),(3,10),(4,0)],[("A",50,0),("B",50,1),("C",0,1)]),
("INSERT INTO orders VALUES(9,'A',90),(3,'B',80);INSERT INTO events VALUES(1,1,9,55,'ok'),(2,2,9,55,'ok');",[(9,90),(3,0)],[("B",80,0),("A",0,1)])])}

def grade(task,files):
    _,inputs,targets=tasks[task]
    a,b=[files[t] for t in targets]
    if task=="release":
        return [json.loads(a)==["base","kv","auth","queue","trace","jobs","web","api"],
                json.loads(b)=={"C":["base","kv","queue"],"B":["auth","jobs"],"A":["trace","web","api"]}]
    view,tests=cases[task]
    results=[]
    for data,rows,totals in tests:
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript(next(iter(inputs.values()))+data)
            db.execute("PRAGMA trusted_schema=OFF")
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH,100000)
            db.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH,16000)
            db.set_progress_handler(lambda:1,300000)
            db.execute("CREATE VIEW "+view+" AS "+a)
            db.execute("PRAGMA query_only=ON")
            reads=set()
            def auth(op,name,field,*rest):
                if op==sqlite3.SQLITE_READ:
                    reads.add(name.lower())
                if op==sqlite3.SQLITE_FUNCTION and field.lower() in ("load_extension","readfile","writefile"):
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK if op in (sqlite3.SQLITE_READ,sqlite3.SQLITE_FUNCTION,sqlite3.SQLITE_SELECT) else sqlite3.SQLITE_DENY
            db.set_authorizer(auth)
            results.append(sorted(db.execute("SELECT * FROM "+view).fetchmany(100))==sorted(rows))
            reads.clear()
            results.append(db.execute(b).fetchmany(100)==totals and view in reads)
    return results
if __name__=="__main__":
    for root in sys.argv[1:]:
        for f in sorted(Path(root).glob("*/*/metrics.json")):
            m=json.loads(f.read_text(encoding="utf8"))
            try:
                scores=grade(f.parent.name,json.loads(f.with_name("outputs.json").read_text(encoding="utf8")))
                score=str(sum(scores))+"/"+str(len(scores))
            except Exception as e: score=str(e)[:60]
            print(f.parent,score,m)
