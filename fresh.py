"""Fresh ES2020 repository exercises, scored separately in a restricted JS context."""
import challenges

def fixture(goal, spec, a, b, body1, body2):
    return (f"{goal} Read spec.md. Edit {a} and {b} only. Plain JS without imports or exports. Both files run in the same scope.",
            {"spec.md":spec,a:body1,b:body2},[a,b])

challenges.tasks.update({
"streaks":fixture("Fix daily streak calculation.",
"days(rows) receives [integer day,boolean active] pairs. Last input per day wins. Return unique active days ascending. longest(rows) uses days and returns [startDay,length] of the longest consecutive active run, earliest start on a tie, [null,0] if empty. No mutation. Negative days possible.",
"days.js","best.js","function days(rows){return rows.map(r=>r[0])}","function longest(rows){return [null,0]}"),
"routes":fixture("Implement routing and grouping.",
"choose(path,rules) takes an absolute path and [prefix,label] pairs. Match whole path segments only, case sensitive. Root / matches everything. Most specific wins, last input breaks ties. Return null for no match. No trailing slash except root, no empty segments. group(paths,rules) calls choose and returns [label,count] pairs including nulls, in first appearance order. No mutation. Labels arbitrary strings.",
"match.js","group.js","function choose(path,rules){return null}","function group(paths,rules){return []}"),
"ledger":fixture("Debug event reconciliation.",
"delta(events) receives unordered [time,account,balance] triples. Per account compute last minus first balance by time; for identical account/time last input wins. Return [account,change] pairs in ascending ASCII account order. summarize(events) calls delta, returns [sumOfGains,absoluteSumOfLosses,numberUnchanged]. Arbitrary ASCII account strings. Do not mutate.",
"events.js","total.js","function delta(events){return events.map(e=>[e[1],e[0]])}","function summarize(events){return [0,0,0]}"),
"bands":fixture("Implement range exclusions.",
"carve(length,blocked) returns sorted maximal nonempty half-open integer intervals covering [0,length) except union of blocked [start,end) pairs, ignoring empty/reversed ranges. Clip to bounds. place(length,blocked,n) uses carve to return earliest start fitting n consecutive free slots or -1 if impossible or n<=0. No input mutation or per-slot enumeration.",
"ranges.js","place.js","function carve(length,blocked){return []}","function place(length,blocked,n){return -1}"),
"tickets":fixture("Debug queue scheduling.",
"collapse(events) takes [id,version,priority,deleted] rows, last wins on equal version. Return surviving original rows in first-seen ID order, excluding deleted winners. dispatch(events,n) uses collapse, returns up to n IDs sorted by descending priority, ties by first seen. n<=0 means empty. IDs are arbitrary strings, numeric fields integers. Do not mutate input.",
"state.js","queue.js","function collapse(events){return events.filter(e=>!e[3])}","function dispatch(events,n){return collapse(events).slice(0,n).map(e=>e[0])}"),
"meter":fixture("Implement consumption billing.",
"units(readings,wrap) receives [integer timestamp, integer value] pairs, unsorted. Last input wins at equal timestamp. Sum consecutive chronological differences, adding wrap on each negative difference. Zero with fewer than two unique timestamps. invoice(groups,wrap,free,rate) returns total integer charge, using units per group; each group has its own free allowance then costs rate per started block of 10 excess units. Never mutate inputs.",
"units.js","charge.js","function units(readings,wrap){return 0}","function invoice(groups,wrap,free,rate){return 0}"),
"scanner":fixture("Repair the escaped field parser.",
"splitRow(s) splits on unescaped | preserving empty fields. Backslash quotes the next character (any), discard that backslash. A final unmatched backslash is literal. collect(lines) uses splitRow, ignores rows other than exactly two fields and empty keys, groups values by exact key, returns array of [key,values] pairs in first key order. No trimming or sorting.",
"parse.js","group.js","function splitRow(s){return s.split('|')}","function collect(lines){return lines.map(splitRow)}"),
"telemetry":("Use repository tools to follow referenced files from entry.txt. Fix decode.js and ingest.js only. Plain JS without imports or exports in shared scope.",
{"entry.txt":"active: routes/current.json","routes/current.json":'{"contract":"specs/live.md","scale":"specs/rates.json"}',"routes/stale.md":"Round up all outputs","specs/live.md":"decode(s) accepts only signed or unsigned base-10 integer strings followed immediately by a case-sensitive known unit. No whitespace. Return scaled integer or null. ingest(lines) uses decode on each line, returns [sumOfValidValues, arrayOfInvalidZeroBasedIndices]. Treat zero as valid. Embed active scales. No I/O.","specs/rates.json":'{"ms":1,"s":1000,"min":60000}',"decode.js":"function decode(s){return parseInt(s)}","ingest.js":"function ingest(lines){return lines.map(decode)}"},["decode.js","ingest.js"])})
challenges.tasks.update({
"leases":fixture("Repair the reservation timeline.",
"mergeSlots(rows) takes integer [start,end] pairs. Drop end<=start, merge overlapping or touching intervals and return sorted pairs. freeSlots(rows,a,b) uses mergeSlots to list maximal uncovered intervals inside [a,b), empty if b<=a. No mutation.",
"merge.js","free.js","function mergeSlots(rows){return rows}","function freeSlots(rows,a,b){return [[a,b]]}"),
"ledger":fixture("Repair credit reversals.",
"settle(rows) takes [account,id,amount] with string keys and signed integer amounts. Last amount wins per account and id, even zero. Return [account,total] pairs in first account order including zero totals. leaders(rows,k) uses settle and returns at most k positive pairs by descending total then first appearance. Integer k<=0 gives []. No mutation.",
"balance.js","top.js","function settle(rows){return rows}","function leaders(rows,k){return settle(rows).slice(0,k)}")})
if __name__=="__main__":
    challenges.main()
