import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from engineering.test_runner.test_executor import Deadline, run_command

# Each descendant holds a TCP listener. Connecting before timeout proves it
# actually ran; inability to connect afterwards proves resource release.
import socket
import threading

LEAF = """import socket,sys,time
from pathlib import Path
s=socket.socket()
s.bind(('127.0.0.1',0))
s.listen()
Path(sys.argv[1]).write_text(str(s.getsockname()[1]))
time.sleep(60)
"""
PARENT = """import subprocess,sys,time
from pathlib import Path
root=Path(sys.argv[1])
subprocess.Popen([sys.executable,str(root/'child.py'),str(root)])
while not (root/'grandchild.port').exists(): time.sleep(.02)
time.sleep(60)
"""
CHILD = """import subprocess,sys,time,socket
from pathlib import Path
root=Path(sys.argv[1])
s=socket.socket()
s.bind(('127.0.0.1',0))
s.listen()
(root/'child.port').write_text(str(s.getsockname()[1]))
subprocess.Popen([sys.executable,str(root/'leaf.py'),str(root/'grandchild.port')])
time.sleep(60)
"""

class ProcessTreeTests(unittest.TestCase):
    def test_real_tree_timeout_and_independent_process(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for name,code in [('leaf.py',LEAF),('child.py',CHILD),('parent.py',PARENT)]:
                (root/name).write_text(code)
            independent=subprocess.Popen([sys.executable,str(root/'leaf.py'),str(root/'independent.port')])
            self.addCleanup(lambda: (independent.kill(),independent.wait()) if independent.poll() is None else None)
            observed={}
            def observe():
                end=time.monotonic()+7
                while time.monotonic()<end:
                    for name in ('child','grandchild','independent'):
                        try:
                            port=int((root/(name+'.port')).read_text())
                            with socket.create_connection(('127.0.0.1',port),timeout=.2):
                                observed[name]=port
                        except (OSError,ValueError):
                            pass
                    if len(observed)==3:
                        return
                    time.sleep(.02)
            thread=threading.Thread(target=observe)
            thread.start()
            r=run_command([sys.executable,str(root/'parent.py'),str(root)],root,os.environ,root/'tree.log',Deadline(8))
            thread.join()
            self.assertEqual(set(observed),{'child','grandchild','independent'})
            self.assertEqual(r['status'],'ERROR')
            self.assertEqual(r['reason'],'timeout')
            self.assertEqual(r['tree_cleanup'],'confirmed')
            for name in ('child','grandchild'):
                with self.assertRaises(OSError):
                    socket.create_connection(('127.0.0.1',observed[name]),timeout=.5)
            with socket.create_connection(('127.0.0.1',observed['independent']),timeout=.5):
                self.assertIsNone(independent.poll())
            independent.kill()
            independent.wait()
            print("FINAL-05.1 parent timeout, child/grandchild listeners closed, unrelated process alive",flush=True)

    def test_normal(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            r=run_command([sys.executable,'-c','print("normal")'],root,os.environ,root/'normal.log',Deadline(5))
            self.assertEqual((r['status'],r['exit_code'],r['tree_cleanup']),('COMPLETED',0,'confirmed'))

    def test_unexpected_descendant_after_normal_exit(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/'leaf.py').write_text(LEAF)
            code="import subprocess,sys,time; from pathlib import Path; p=Path(sys.argv[1]); subprocess.Popen([sys.executable,str(p/'leaf.py'),str(p/'leaf.port')]); exec('while not (p/\"leaf.port\").exists(): time.sleep(.02)')"
            r=run_command([sys.executable,'-c',code,str(root)],root,os.environ,root/'leftover.log',Deadline(5))
            self.assertEqual(r['status'],'ERROR')
            self.assertIn('descendants',r['reason'])
