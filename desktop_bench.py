"""Optional local measurement. Requires psutil, Windows and System.Speech."""
import json, os, subprocess, time, statistics
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.request import urlopen
import psutil
from pavilion.agent import Agent
from pavilion.projects import home_repository
from pavilion.server import serve

if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        root = Path(tmp)/"home"
        agent = Agent(home_repository(root),root/"state",desktop=True)
        server = serve(agent,0,kind="home")
        Thread(target=server.serve_forever,daemon=True).start()
        try:
            proc = psutil.Process()
            url = "http://127.0.0.1:%d/" % server.server_port
            samples = []
            for i in range(31):
                start = time.perf_counter()
                with urlopen(url,timeout=3) as response:
                    assert b"assistant-dock" in response.read()
                if i:
                    samples.append(1000*(time.perf_counter()-start))
            results = dict(home_median_ms=statistics.median(samples),
                           home_p95_ms=sorted(samples)[28],idle_cpu_percent=proc.cpu_percent(3),
                           python_rss_mib=proc.memory_info().rss/2**20)
        finally:
            server.shutdown()
            server.server_close()
    exe = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    start = time.perf_counter()
    with subprocess.Popen([exe,"-NoProfile","-NonInteractive","-File","pavilion/wake.ps1","-SelfTest"],
                          stdout=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW) as child:
        p = psutil.Process(child.pid)
        peak = 0
        while child.poll() is None:
            if time.perf_counter()-start>20:
                child.kill()
                raise TimeoutError
            try:
                peak=max(peak,p.memory_info().rss)
            except psutil.NoSuchProcess:
                break
            time.sleep(.02)
        output=child.communicate()[0]
        assert child.returncode==0 and b"hey jarvis" in output.lower()
        results.update(wake_selftest_seconds=time.perf_counter()-start,wake_sampled_peak_mib=peak/2**20)
    print(json.dumps(results,indent=2))
