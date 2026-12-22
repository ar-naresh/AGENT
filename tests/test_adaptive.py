import json
import unittest
from unittest.mock import Mock, patch
from pavilion.adaptive import AdaptiveModel, NvidiaFailoverModel, MINI, KIMI, initial
from pavilion.agent import Agent
from pavilion.budget import Ledger, Options
from pavilion.connections import Connection, PRESETS
from pavilion.provider import ProviderError, ProviderTimeout


class Routing(unittest.TestCase):
    def setUp(self):
        connection = Connection("a", "test", "chat", PRESETS["nvidia"].url, "bearer", "dummy")
        self.model = AdaptiveModel(KIMI, connection, "fix typo", "code")


    def test_local_reviewer_cooldown(self):
        group = Mock()
        group._infer.side_effect = ProviderTimeout()
        ledger = Ledger(Options.parse(dict(autoModel=True,calls=3,advisers=True)))
        for _ in range(2):
            self.assertIn("delimiter",Agent._advise(group,self.model,"validate paths","", "r",float("inf"),ledger))
        self.assertEqual(group._infer.call_count,1)
        self.assertIn(MINI,self.model.ready())

    def test_delimiter(self):
        from pavilion.adaptive import review_final_edit
        code = """if(row.charCodeAt(0)!==44)return false;
        const parts=row.split(",");
        for(let i=0;i<parts.length;i++){if(parts[i]==="")return false;}"""
        args=dict(old="",new=code,path="parser.js")
        with self.assertRaisesRegex(ValueError,"empty first"):
            review_final_edit("parse",args)
        review_final_edit("parse",dict(args,new=code.replace("row.split","row.slice(1).split")))

    def test_levels(self):
        self.assertEqual(initial("summarize", "plan"), (MINI, "low"))
        self.assertEqual(initial("debug deadlock", "code"), (KIMI, "high"))
        body = json.loads(self.model.make_request([], []).data)
        self.assertEqual(body["chat_template_kwargs"]["reasoning_effort"], "medium")
        self.model.repair()
        message = dict(role="assistant", content="ok", wire=dict(source_model=MINI, reasoning_content="private"))
        body = json.loads(self.model.make_request([message], []).data)
        self.assertEqual(body["model"], KIMI)
        self.assertEqual(body["reasoning_effort"], "high")
        self.assertNotIn("reasoning_content", body["messages"][0])

    def test_direct_nim_uses_fallback_for_model_unavailable(self):
        with patch.dict("os.environ", {"NVIDIA_API_KEY": "dummy-key"}, clear=False):
            model = NvidiaFailoverModel("missing/model", "fix typo", "code")
        self.assertEqual(model.model, "missing/model")
        self.assertTrue(model.fallback(ProviderError("NVIDIA model not found.")))
        self.assertEqual(model.model, MINI)

    def test_bounded(self):
        ledger = Ledger(Options(calls=2))
        self.model.complete = Mock(side_effect=[ProviderError("returned HTTP 503."), {"content":"ok"}])
        Agent._infer(Mock(), self.model, [], [], "run", float("inf"), ledger)
        self.assertEqual(ledger.calls, 2)
        self.assertEqual(self.model.model, KIMI)
        self.assertFalse(self.model.fallback(ProviderTimeout()))

    def test_limit(self):
        self.model.complete = Mock(side_effect=ProviderTimeout())
        with self.assertRaisesRegex(ValueError, "request limit"):
            Agent._infer(Mock(), self.model, [], [], "run", float("inf"), Ledger(Options(calls=1)))
        self.assertEqual(self.model.complete.call_count, 1)

    def test_exclusions(self):
        for status in (400,401,403,429):
            self.assertFalse(self.model.fallback(ProviderError(f"returned HTTP {status}.")))
        self.model.repair()
        self.assertTrue(self.model.fallback(ProviderTimeout()))
        self.model.repair()
        self.assertEqual(self.model.model, MINI)

    def test_trial_switches_within_budget(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from pavilion.connections import Connections
        from pavilion.trials import run

        account = Connections()
        entry = account.add({"preset": "nvidia", "key": "dummy"})
        seen = []

        def simulate(adapter, messages, tools):
            seen.append(adapter.model)
            if adapter.model == MINI:
                raise ProviderError("returned HTTP 503.")
            return {"content": "Fixture only."}

        with TemporaryDirectory() as root, patch.object(AdaptiveModel, "complete", simulate):
            scores = list(run(Path(root) / "mini", None, KIMI, connections=account,
                              connection=entry.id, auto=True))
            self.assertEqual(seen, [MINI, KIMI, KIMI])
            self.assertEqual([s["metrics"]["calls"] for s in scores], [2, 1])
    def test_named_sources(self):
        from pavilion.workspace import Workspace
        workspace = Mock()
        workspace._text.side_effect = {"a.sql":"a", "b.csv":"b", "large.py":"x"*3073}.get
        self.assertEqual(Workspace.named_sources(workspace, "Read a.sql and b.csv. Edit a.sql."), {"a.sql":"a","b.csv":"b"})
        self.assertEqual(Workspace.named_sources(workspace, "Read large.py"), {})
        workspace._text.side_effect = ValueError("credential")
        self.assertEqual(Workspace.named_sources(workspace, "Read secret.txt"), {})

    def test_single_edit_finishes_without_followup(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from pavilion.connections import Connections
        from pavilion.trials import run
        from pavilion.benchmark import TASKS

        account = Connections()
        entry = account.add({"preset": "nvidia", "key": "dummy"})
        seen = []

        def simulate(adapter, messages, tools):
            seen.append((adapter.effort, [t["function"]["name"] for t in tools]))
            fixture = TASKS["queue"]
            args = {"path":fixture.target, "old":fixture.original.strip(), "new":"SELECT 1;"}
            return {"tool_calls":[{"id":"a","type":"function","function":{
                "name":"replace_and_finish","arguments":json.dumps(args)}}]}

        with TemporaryDirectory() as root, patch.object(AdaptiveModel, "complete", simulate):
            score = next(run(Path(root) / "trial", None, MINI, connections=account,
                             connection=entry.id, auto=True))
            self.assertEqual(score["status"], "completed")
            self.assertEqual(score["accepted"], 0)
            self.assertEqual(len(seen), 1)
            self.assertEqual(seen[0][0], "low")
            self.assertIn("replace_and_finish", seen[0][1])

    def test_compact_routing(self):
        model = AdaptiveModel(MINI, self.model.connection, "multi-file update", "code")
        model.compact_task("multi-file update one two", {"one":"x","two":"y"})
        self.assertEqual((model.model,model.effort),(MINI,"low"))
        model = AdaptiveModel(MINI, self.model.connection, "multi-file security audit", "code")
        model.compact_task("multi-file security audit", {"one":"x"})
        self.assertEqual(model.model,KIMI)

    def test_rate_delay(self):
        from pavilion.provider import RateLimit
        agent = Mock()
        agent.cancelled.wait.side_effect = lambda _: setattr(self.model.connection.routes, "blocked", 0.0)
        ledger = Ledger(Options(calls=3))
        self.model.complete = Mock(side_effect=[RateLimit("NIM","5"),{"content":"ok"},RateLimit("NIM")])
        Agent._infer(agent,self.model,[],[],"run",float("inf"),ledger)
        agent.cancelled.wait.assert_called_once()
        self.assertAlmostEqual(agent.cancelled.wait.call_args.args[0], 5, delta=0.25)
        self.assertEqual(ledger.calls,2)
        self.assertEqual(self.model.model,MINI)
        with self.assertRaises(RateLimit):
            Agent._infer(agent,self.model,[],[],"run",float("inf"),ledger)
        self.assertEqual(agent.cancelled.wait.call_count,1)
        self.assertIsNone(RateLimit("NIM","tomorrow").delay)

    def test_reference_cycle(self):
        from pavilion.workspace import Workspace
        workspace = Mock()
        workspace.tracked = {"a.txt","b.txt","c.txt"}
        workspace._text.side_effect = {"a.txt":"b.txt","b.txt":"a.txt c.txt","c.txt":"z"*4000}.__getitem__
        self.assertEqual(set(Workspace.named_sources(workspace,"Read a.txt")),{"a.txt"})
        self.assertEqual(set(Workspace.named_sources(workspace,"Follow referenced files from a.txt")),{"a.txt","b.txt"})

    def test_multi_finish(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from pavilion.connections import Connections
        from pavilion.trials import run
        from pavilion.benchmark import TASKS
        account=Connections()
        entry=account.add({"preset":"nvidia","key":"dummy"})
        fixture=TASKS["queue"]
        edits=[(fixture.target,fixture.original.strip()), (fixture.source,fixture.data.strip())]
        calls=[{"id":str(i),"type":"function","function":{"name":"replace_and_finish",
                "arguments":json.dumps({"path":name,"old":old,"new":"SELECT 2;"})}}
                for i,(name,old) in enumerate(edits)]
        with TemporaryDirectory() as root, patch.object(AdaptiveModel,"complete",return_value={"tool_calls":calls}):
            result=next(run(Path(root)/"trial",None,MINI,connections=account,connection=entry.id,auto=True))
            self.assertEqual(result["status"],"completed")
            self.assertEqual(result["metrics"]["calls"],1)
            self.assertFalse(result["accepted"])

    def test_select_only_contract(self):
        from pavilion.adaptive import query_only_edit
        args = dict(path="query.sql", old="SELECT 0;", new="CREATE VIEW something AS SELECT 2;")
        sources = {"query.sql": args["old"]}
        request = "Write query.sql as one SQLite SELECT."
        self.assertEqual(query_only_edit(request,args,sources)["new"], "SELECT 2;")
        self.assertIs(query_only_edit("Create view with one SELECT in query.sql",args,sources),args)
        self.assertIs(query_only_edit(request,args,{}),args)
        multi = dict(args,new=args["new"]+" SELECT 3;")
        self.assertIs(query_only_edit(request,multi,sources),multi)


    def test_query_compilation(self):
        from pavilion.adaptive import check_query
        sources = {"a.sql":"SELECT 0;", "schema.sql":"CREATE TABLE items(i INTEGER, j INTEGER);"}
        args = dict(path="a.sql", old="SELECT 0;", new="SELECT j FROM (SELECT i FROM items)")
        with self.assertRaisesRegex(ValueError, "no such column"):
            check_query("SQLite", args, sources)
        for query in ["SELECT j FROM items", "SELECT i FROM external_view", "SELECT 1"]:
            check_query("SQLite", dict(args,new=query), sources)


    def test_throttle_timeout_then_third(self):
        from pavilion.adaptive import RESERVES
        from pavilion.provider import RateLimit
        from unittest.mock import patch
        account=self.model.connection
        account.routes.catalog=frozenset([RESERVES[0]])
        adapter=AdaptiveModel(MINI, account, "fix typo", "code")
        ledger=Ledger(Options(calls=4))
        fake=Mock()
        clock=[1.]
        fake.cancelled.wait.side_effect=lambda n:clock.__setitem__(0,clock[0]+n)
        seen=[]
        def respond(*args):
            seen.append(adapter.model)
            if len(seen)==1: raise RateLimit("NIM","4")
            if len(seen)==2: raise ProviderTimeout()
            if len(seen)==3: raise ProviderError("Could not reach server.")
            return {"content":"ok"}
        adapter.complete=respond
        with patch("time.monotonic",side_effect=lambda:clock[0]):
            Agent._infer(fake,adapter,[],[],"run",100,ledger)
        self.assertEqual(seen,[MINI,MINI,KIMI,RESERVES[0]])
        self.assertNotIn("reasoning_effort", json.loads(adapter.make_request([],[]).data))
        self.assertEqual(ledger.calls,4)

    def test_adviser_reserves_writer(self):
        group = Mock()
        group._infer.return_value={"content":"edge case"}
        group.store.event=Mock()
        ledger=Ledger(Options.parse(dict(autoModel=True,calls=2,advisers=True)))
        result=Agent._advise(group,self.model,"debug", "code", "r",float("inf"),ledger)
        self.assertIn("Test planner",result)
        self.assertEqual(group._infer.call_count,1)
        self.assertTrue(group._infer.call_args.kwargs["adviser"])
        self.assertEqual(group._infer.call_args.args[2],[])
        self.assertEqual(Agent._advise(group,self.model,"debug","code","r",0,ledger),"")

    def test_authorization_failure_no_retry(self):
        for code in (401,403):
            self.model.complete = Mock(side_effect=ProviderError(f"returned HTTP {code}."))
            with self.assertRaises(ProviderError):
                Agent._infer(Mock(),self.model,[],[],"run",float("inf"),Ledger(Options()))
            self.assertEqual(self.model.complete.call_count,1)

    def test_cancelled_cooldown(self):
        from pavilion.provider import RateLimit
        from pavilion.agent import Cancelled
        fake=Mock()
        fake.cancelled.wait.side_effect=Cancelled()
        self.model.complete=Mock(side_effect=RateLimit("NIM","4"))
        with self.assertRaises(Cancelled):
            Agent._infer(fake,self.model,[],[],"run",float("inf"),Ledger(Options()))
        self.assertEqual(self.model.complete.call_count,1)

    def test_empty_reply_is_transient_but_refusal_is_not(self):
        for reason, retry in [("stop",True),("content_filter",False)]:
            model=AdaptiveModel(MINI,self.model.connection,"simple","chat")
            with self.assertRaises(ProviderError) as exc:
                model.parse_payload({"choices":[{"finish_reason":reason,"message":{"role":"assistant","content":""}}]})
            self.assertEqual(model.fallback(exc.exception),retry)

    def test_provider_http_date(self):
        from pavilion.provider import RateLimit
        from unittest.mock import patch
        with patch("pavilion.provider.time.time",return_value=0):
            self.assertEqual(RateLimit("NIM","Thu, 01 Jan 1970 00:00:21 GMT").delay,21)

    def test_guard_stops_placeholder(self):
        from pavilion.adaptive import review_final_edit
        args=dict(path="events.js",old="return 0",new="if(t<first){ /* unreachable placeholder */ }")
        with self.assertRaisesRegex(ValueError,"Unfinished"):
            review_final_edit("Implement it",args)
        review_final_edit("Create a scaffold",args)

    def test_local_review_checklists_and_adviser_fallback(self):
        from pavilion.adaptive import local_review
        self.assertIn("touching", local_review("merge overlapping intervals"))
        self.assertIn("aliases", local_review("topological graph order"))
        self.assertIn("__proto__", local_review("plain js dictionary keys"))

        ledger = Ledger(Options.parse(dict(autoModel=True, calls=5, advisers=True)))
        self.model.complete = Mock(side_effect=[ProviderError("returned HTTP 503."), {"content": "Check bounds."}])
        res = Agent._infer(Mock(), self.model, [], [], "run", float("inf"), ledger, adviser=True)
        self.assertEqual(res["content"], "Check bounds.")
        self.assertEqual(self.model.complete.call_count, 2)

    def test_http_200_error_payload_and_remote_transient_retry(self):
        from io import BytesIO
        from http.client import RemoteDisconnected
        from pavilion.connections import ConnectedModel
        from pavilion.provider import RateLimit

        conn = Connection("b", "remote", "chat", "https://api.example.test/v1/chat/completions", "bearer", "k")
        remote = ConnectedModel("m1", conn)
        with patch.object(remote, "open", return_value=BytesIO(json.dumps({"error": {"code": 429, "message": "slow down"}}).encode())):
            with self.assertRaises(RateLimit):
                remote.complete([], [])

        agent = Mock()
        agent.cancelled.wait.return_value = False
        remote.open = Mock(side_effect=[
            RemoteDisconnected("dropped"),
            BytesIO(json.dumps({"choices": [{"message": {"content": "recovered"}}]}).encode()),
        ])
        out = Agent._infer(agent, remote, [], [], "run", float("inf"), Ledger(Options(calls=3)))
        self.assertEqual(out["content"], "recovered")
        self.assertEqual(remote.open.call_count, 2)
