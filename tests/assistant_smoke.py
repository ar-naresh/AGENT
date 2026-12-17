"""No microphone or live desktop access. Synthetic audio events and a loopback vision model."""
import json, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from unittest.mock import patch
from playwright.sync_api import sync_playwright, expect
from pavilion.agent import Agent
from pavilion.projects import home_repository
from pavilion.server import serve


class AssistantBrowser(TestCase):
    def test_session(self):
        requests=[]
        class Model(BaseHTTPRequestHandler):
            def do_POST(self):
                payload=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append(payload)
                frame=isinstance(payload["messages"][-1]["content"],list)
                result="Choose the blue field. [[point:400,500]]" if frame else "Status green."
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"choices":[{"message":{"content":result}}]}).encode())
        with TemporaryDirectory() as tmp, sync_playwright() as pw, ThreadingHTTPServer(("127.0.0.1",0),Model) as model:
            root=Path(tmp)
            agent=Agent(home_repository(root/"home"),root/"home/state",local_port=model.server_port,desktop=True)
            replies=[{"kind":"ready"},{"kind":"wake"},{"kind":"transcript","text":"Give me a short status report"}]
            def simulate(data):
                if data["cmd"]=="start":return {"owner":"fake"}
                if data["cmd"]=="diagnose":return {"kind":"diagnostic","ok":True,"text":"Mic OK (peak 35/100)","recognizers":[{"culture":"en-US"}],"devices":["Test Mic"]}
                return {"events":[replies.pop(0)] if replies else []}
            with patch("pavilion.listener.Listener") as fake:
                fake.return_value.action.side_effect=simulate
                server=serve(agent,0,kind="home")
            for x in [server,model]:Thread(target=x.serve_forever,daemon=True).start()
            browser=pw.chromium.launch()
            try:
                page=browser.new_page(viewport={"width":1200,"height":760})
                errors=[]
                page.on("pageerror",lambda e: errors.append(str(e)))
                page.add_init_script("""
                    sessionStorage.setItem('provider-choice',JSON.stringify({provider:'local',model:'synthetic'}));
                    navigator.mediaDevices.getDisplayMedia = async () => {
                        const canvas=window.fixture=document.createElement('canvas');
                        canvas.width=480;canvas.height=300;
                        const ctx=canvas.getContext('2d');
                        ctx.fillStyle='#245ba9';ctx.fillRect(0,0,480,300);
                        return canvas.captureStream(3);
                    };
                    Object.defineProperty(window,'speechSynthesis',{value:{
                      getVoices:()=>[{name:'test',voiceURI:'test',lang:'en',localService:true}],
                      addEventListener:()=>{},cancel:()=>window.cancelled=true,speak:s=>window.spoken=s.text
                    }});
                    window.SpeechSynthesisUtterance=class{constructor(text){this.text=text;}};
                """)
                page.set_default_timeout(10000)
                loc=page.locator
                page.goto(f"http://127.0.0.1:{server.server_port}")
                expect(loc("#model-title")).to_have_text("synthetic")
                loc("#assistant-toggle").click()
                loc("#persona").select_option("copilot")
                loc("#handsfree").check()
                loc("#listen-toggle").click()
                expect(loc("#answer")).to_have_text("Status green.")
                self.assertIn("calm",requests[0]["messages"][0]["content"])
                self.assertEqual(page.evaluate("window.spoken"),"Status green.")
                replies.append({"kind":"interrupt"})
                expect(loc("#assistant-state")).to_have_text("Paused")
                self.assertTrue(page.evaluate("window.cancelled"))
                loc("#listen-toggle").click()
                replies.extend([{"kind":"dictating"},{"kind":"transcript","text":"Desktop workflow tab then type Hello"}])
                loc("#dictate-now").click()
                expect(loc("#workflow-script")).to_have_value("tab\ntype Hello")
                self.assertEqual(len(requests),1)
                with patch.object(agent.desktop,"bind",return_value={"title":"Trial","binding":"abc"}), patch.object(agent.desktop,"run_plan",return_value={"steps":2,"title":"Trial"}) as run:
                    loc("#desktop-bind").click()
                    expect(loc("#workflow-target")).to_have_text("Trial")
                    expect(loc("#workflow-script")).to_be_visible()
                    loc("#workflow-script").fill("tab\nenter")
                    loc("#workflow-ok").check()
                    loc("#workflow-script").fill("tab\nleft")
                    expect(loc("#workflow-run")).to_be_disabled()
                    loc("#workflow-ok").check()
                    loc("#workflow-run").click()
                    expect(loc("#desktop-status")).to_contain_text("2 steps")
                    run.assert_called_once_with("tab\nleft","abc",True)
                loc("#screen-share").click()
                expect(loc("#screen-video")).to_be_visible()
                loc("#keep-screen").check()
                page.keyboard.press("Escape")
                expect(loc("#live-changes")).to_contain_text("changed")
                self.assertEqual(len(requests),1)
                loc("#guide-now").click()
                loc("#start").click()
                expect(loc("#guide-label")).to_contain_text("Choose the blue field.")
                self.assertEqual(len(requests),2)
                loc("#assistant-close").click()
                self.assertTrue(page.evaluate("document.querySelector('#screen-video').srcObject===null"))
                loc("#configure").click()
                loc("#audio-settings summary").click()
                loc("#diagnose-voice").click()
                expect(loc("#voice-diagnostic")).to_contain_text("Mic OK")
                self.assertEqual(errors,[])
            finally:
                browser.close()
                server.shutdown()
                server.server_close()
                model.shutdown()
                agent.shutdown()

