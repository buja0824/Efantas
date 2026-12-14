"""LAN hints and identity matching; no real SSH or device mutation."""
import importlib.util
import json
from pathlib import Path
import threading
import time
import sys
from tempfile import TemporaryDirectory
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QProcessEnvironment
from PySide6.QtTest import QTest
ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('lan',ROOT/'deploy/desktop_preview/lan_discovery.py');lan=importlib.util.module_from_spec(spec);spec.loader.exec_module(lan)
def packet(host='192.168.1.3',port=22,uid='123456abcdef'):
    return {'service':'_efantas._tcp.local','devices':[{'contract_ok':True,'role':'device','txt':{'id':uid,'api_port':'0','name':'<img src=x>','model':'embedded'},'connect':{'method':'ssh','host':host,'port':port}}]}
class LanTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_advertisement_is_hint_not_api_connection(self):
        row=lan.devices(packet())[0]
        self.assertFalse(row['verified']);self.assertNotIn('origin',row);self.assertTrue(row['supported'])
        self.assertFalse(lan.devices(packet(port=2222))[0]['supported'])
        p=packet();p['devices'][0]['connect']['runner_dir']='~/custom/runtime'
        self.assertFalse(lan.devices(p)[0]['supported'])
    def test_malformed_and_nonlocal_advertisements_are_rejected(self):
        for host in ('127.0.0.1','0.0.0.0','224.0.0.1','8.8.8.8','--flag','host;touch /tmp/unwanted','::1'):
            self.assertEqual(lan.devices(packet(host=host)),[])
        for uid in ('none','../../etc','123456abcdef<img>'):
            self.assertEqual(lan.devices(packet(uid=uid)),[])
        for port in (True,0,70000,'22'):
            self.assertEqual(lan.devices(packet(port=port)),[])
        with self.assertRaises(ValueError):lan.devices({'service':'bad','devices':[]})
        p=packet();p['devices']*=2;self.assertEqual(len(lan.devices(p)),1)
    def test_identity_probe_is_key_only_and_no_advertised_command_can_run(self):
        args=lan.identity_arguments('192.168.1.3','tester',22)
        for option in ('StrictHostKeyChecking=yes','BatchMode=yes','PasswordAuthentication=no','PreferredAuthentications=publickey','ProxyCommand=none','ClearAllForwardings=yes'):
            self.assertIn(option,args)
        self.assertEqual(args[-1],'sha256sum /etc/machine-id')
        with self.assertRaises(ValueError):lan.identity_arguments('192.168.1.3','user;command',22)
    def test_identity_and_host_fingerprint_both_required(self):
        out='123456abcdef'+'0'*52+'  /etc/machine-id\n';err='debug1: Server host key: ssh-ed25519 SHA256:Abc123+xyz/\n'
        self.assertTrue(lan.identity_result(0,out,err,'123456abcdef')[0])
        self.assertFalse(lan.identity_result(255,out,err,'123456abcdef')[0])
        self.assertFalse(lan.identity_result(0,out,err,'000000000000')[0])
        self.assertFalse(lan.identity_result(0,out,'','123456abcdef')[0])
    def test_installed_discovery_needs_no_running_server(self):
        with TemporaryDirectory() as temp:
            script=Path(temp)/'discover.py';script.write_text('import json; print('+repr(json.dumps(packet()))+')')
            client=lan.LanDiscovery(QProcessEnvironment.systemEnvironment);values=[]
            client.found.connect(lambda rows,msg:values.append(rows))
            try:
                client.scan_installed(sys.executable,script);deadline=time.monotonic()+4
                while not values and time.monotonic()<deadline:QTest.qWait(20)
                self.assertEqual(values[0][0]['host'],'192.168.1.3');self.assertIsNone(client.process)
            finally:client.cancel();client.deleteLater()

    def test_real_http_scan_is_loopback_only_and_never_calls_ssh(self):
        calls=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_):pass
            def do_GET(self):
                calls.append(self.path);data=json.dumps(packet()).encode();self.send_response(200);self.end_headers();self.wfile.write(data)
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        c=lan.LanDiscovery(QProcessEnvironment.systemEnvironment);values=[];c.found.connect(lambda rows,msg:values.append((rows,msg)))
        try:
            c.scan('http://127.0.0.1:'+str(server.server_port));deadline=time.monotonic()+4
            while not values and time.monotonic()<deadline:QTest.qWait(20)
            self.assertEqual(len(values[0][0]),1);self.assertIsNone(c.process)
            self.assertEqual(calls,['/api/discovery/devices?timeout=2.5'])
            c.scan('http://192.168.1.3:8790');self.assertEqual(values[-1][0],[]);self.assertEqual(len(calls),1)
        finally:c.cancel();c.deleteLater();server.shutdown();server.server_close();thread.join()
if __name__=='__main__':unittest.main()
