"""Independent scanner probes use disposable repositories and fake values."""
import importlib.util
import io
import json
import marshal
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import tarfile
import zlib

import sys
sys.path.insert(0, str(Path(__file__).parent))
import release_privacy_audit as audit


SECRET = b'probe-credential-' + b'ALPHA-739102'
PERSON = b'local-' + b'private-person'


def make_pyz(payload):
    compressed = zlib.compress(payload)
    offset = 12 + len(compressed)
    return b'PYZ\x00' + importlib.util.MAGIC_NUMBER + struct.pack('!i', offset) + compressed + marshal.dumps([('probe_module', (0, 12, len(compressed)))])


def make_carchive(entries):
    blobs = bytearray(); table = bytearray()
    for name, payload, kind in entries:
        compressed = zlib.compress(payload); offset = len(blobs); blobs.extend(compressed)
        encoded = name.encode()+b'\0'; fixed = struct.calcsize(audit.TOC_FORMAT)
        size = fixed+len(encoded); size += (-size) % 16
        table.extend(struct.pack(audit.TOC_FORMAT, size, offset, len(compressed), len(payload), 1, kind))
        table.extend(encoded.ljust(size-fixed, b'\0'))
    cookie_size = struct.calcsize(audit.COOKIE_FORMAT)
    cookie = struct.pack(audit.COOKIE_FORMAT, audit.COOKIE_MAGIC, len(blobs)+len(table)+cookie_size, len(blobs), len(table), 313, b'libpython.so')
    return b'\x7fELF\x00PROBE-BOOTLOADER\n'+blobs+table+cookie


def make_tar(name, data):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode='w:gz') as archive:
        info=tarfile.TarInfo(name);info.size=len(data);archive.addfile(info, io.BytesIO(data))
    return stream.getvalue()


class IndependentAuditTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def inspect(self, data, name='probe.bin', *, context=None, limits=None):
        file = self.root/name;file.parent.mkdir(parents=True, exist_ok=True);file.write_bytes(data)
        scanner=audit.PrivacyAudit(context or audit.Context((SECRET,), (PERSON,)), limits)
        scanner.artifact(self.root)
        return scanner.report()

    def test_literal_secret_crosses_stream_boundary_and_utf16_is_detected(self):
        for data in (b'a'*(audit.CHUNK-7)+SECRET+b'z', SECRET.decode().encode('utf-16le')):
            with self.subTest(kind=len(data)):
                result=self.inspect(data)
                self.assertFalse(result['ok']);self.assertTrue(any(hit['rule']=='secret_literal' for hit in result['findings']))
                self.assertNotIn(SECRET.decode(),json.dumps(result))

    def test_recursive_installer_tar_zip_inspects_contents_without_extraction(self):
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,'w',compression=zipfile.ZIP_DEFLATED) as archive: archive.writestr('module.txt',SECRET)
        packaged=make_tar('application/nested.zip',stream.getvalue())
        result=self.inspect(b'#!/bin/sh\nexit 0'+audit.PAYLOAD_MARKER+packaged,'setup.run')
        self.assertTrue(any(hit['path'].endswith('!module.txt') and hit['rule']=='secret_literal' for hit in result['findings']))
        self.assertEqual(result['inspected']['archive_entries'],2)
        self.assertFalse(any(path.is_dir() for path in self.root.iterdir()))

    def test_carchive_and_pyz_compressed_marshal_are_scanned_without_running_code(self):
        marker=self.root/'must-not-exist'
        code=compile('from pathlib import Path\nPath('+repr(str(marker))+').touch()\nvalue='+repr(SECRET.decode())+'\nidentity='+repr(PERSON.decode()), 'neutral_module.py', 'exec')
        data=make_carchive([('PYZ.pyz',make_pyz(marshal.dumps(code)),b'z')])
        result=self.inspect(data,'application')
        self.assertFalse(marker.exists())
        self.assertEqual(result['inspected']['pyinstaller_entries'],1);self.assertEqual(result['inspected']['pyz_entries'],1)
        rules={hit['rule'] for hit in result['findings']}
        self.assertIn('secret_literal',rules);self.assertIn('host_identity',rules)

    def test_nested_executable_in_tar_receives_compressed_python_inspection(self):
        executable=make_carchive([('entrypoint',marshal.dumps(compile('value='+repr(SECRET.decode()),'neutral.py','exec')),b's')])
        result=self.inspect(make_tar('application/executable',executable),'archive.tar.gz')
        self.assertTrue(any(hit['rule']=='secret_literal' and hit['path'].endswith('!entrypoint') for hit in result['findings']))

    def test_only_exact_current_notice_copyright_line_is_exempt(self):
        line=b'Copyright 2026 '+PERSON
        context=audit.Context((),(PERSON,),line)
        self.assertTrue(self.inspect(b'Product\n'+line+b'\nLicense notice\n','NOTICE',context=context)['ok'])
        self.assertFalse(self.inspect(line+b'\nExtra mention '+PERSON,'NOTICE',context=context)['ok'])
        self.assertFalse(self.inspect(line+b' extra text','NOTICE',context=context)['ok'])
        self.assertFalse(self.inspect(line,'README.md',context=context)['ok'])

    def test_internal_directory_is_blocked_even_with_empty_member(self):
        name='docs'+'/collaboration/'+'private-note.md'
        result=self.inspect(make_tar(name,b''),'archive.tar.gz')
        self.assertTrue(any(hit['rule']=='internal_path' for hit in result['findings']))

    def test_report_redacts_identity_and_secret_from_filenames(self):
        result=self.inspect(SECRET,PERSON.decode()+'/'+SECRET.decode()+'.txt')
        encoded=json.dumps(result)
        self.assertNotIn(PERSON.decode(),encoded);self.assertNotIn(SECRET.decode(),encoded)
        self.assertIn('<redacted>',encoded)

    def test_malformed_and_encrypted_or_unsafe_archives_cannot_pass(self):
        malformed=[('broken.zip',b'PK\x03\x04bad'),('broken.run',b'#!/bin/sh\nexit 0'),
                   ('broken.pyz',b'PYZ\x00bad'),('broken.tar.gz',b'\x1f\x8bbad')]
        for name,data in malformed:
            with self.subTest(name=name): self.assertFalse(self.inspect(data,name)['ok'])
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,'w') as archive: archive.writestr('../private.txt',b'plain')
        self.assertTrue(any(hit['rule']=='archive_path_invalid' for hit in self.inspect(stream.getvalue(),'unsafe.zip')['findings']))

    def test_read_failures_and_expansion_limits_fail_closed(self):
        file=self.root/'unreadable.txt';file.write_text('plain')
        scanner=audit.PrivacyAudit(audit.Context())
        with patch.object(Path,'open',side_effect=PermissionError): scanner.artifact(self.root)
        self.assertTrue(any(hit['rule']=='file_uninspectable' for hit in scanner.report()['findings']))
        result=self.inspect(make_tar('big.bin',b'a'*2048),'limited.tar.gz',context=audit.Context(),limits=audit.Limits(total_bytes=512))
        self.assertTrue(any(hit['rule'] in ('inspection_byte_limit','archive_member_limit') for hit in result['findings']))
        data=make_carchive([('module',b'a'*2048,b's')])
        result=self.inspect(data,'limited-executable',context=audit.Context(),limits=audit.Limits(memory=1024))
        self.assertTrue(any('bounds' in hit['rule'] or 'memory' in hit['rule'] for hit in result['findings']))

    def git(self,repo,*args):
        return subprocess.run(['git','-C',str(repo),*args],check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE).stdout

    def test_worktree_main_env_config_token_and_environment_values_are_only_kept_in_memory(self):
        repo=self.root/'main';repo.mkdir();self.git(repo,'init');self.git(repo,'config','user.name',PERSON.decode());self.git(repo,'config','user.email','private@example.invalid')
        (repo/'tracked.txt').write_text('plain');self.git(repo,'add','tracked.txt');self.git(repo,'commit','-m','fixture')
        client=self.root/'client';self.git(repo,'worktree','add','--detach',str(client))
        (repo/'.env').write_text("export PRIMARY_API_KEY='"+SECRET.decode()+"' # source comment\n")
        config=self.root/'config';config.mkdir();(config/'admin.token').write_text('separate-credential-482903')
        context=audit.load_context(client,environ={'EFANTAS_CONFIG_DIR':str(config),'OTHER_API_KEY':'third-credential-518230','legacyAPIKEY':'fourth-credential-939203','serviceToken':'fifth-credential-749301'},home=self.root/'home')
        self.assertIn(SECRET,context.secrets);self.assertIn(b'separate-credential-482903',context.secrets);self.assertIn(b'third-credential-518230',context.secrets)
        self.assertIn(b'fourth-credential-939203',context.secrets);self.assertIn(b'fifth-credential-749301',context.secrets)
        self.assertIn(PERSON,context.identities)
        scanner=audit.PrivacyAudit(context);scanner.repository(client)
        report=scanner.report();self.assertTrue(report['ok']);self.assertEqual(report['inspected']['repo_files'],1)
        self.assertNotIn(SECRET.decode(),json.dumps(report))

    def test_repository_excludes_ignored_files_but_checks_untracked_and_old_git_blobs(self):
        repo=self.root/'repo';repo.mkdir();self.git(repo,'init');self.git(repo,'config','user.name','Fixture');self.git(repo,'config','user.email','fixture@example.invalid')
        (repo/'.gitignore').write_text('.env\n');(repo/'.env').write_bytes(SECRET)
        (repo/'history.txt').write_bytes(SECRET);self.git(repo,'add','.');self.git(repo,'commit','-m','fixture historical probe')
        (repo/'history.txt').write_text('removed');self.git(repo,'add','.');self.git(repo,'commit','-m','fixture remove')
        (repo/'new.txt').write_bytes(SECRET)
        scanner=audit.PrivacyAudit(audit.Context((SECRET,),()));scanner.repository(repo);scanner.history(repo)
        result=scanner.report();self.assertTrue(any(hit['scope']=='repo' and hit['path']=='new.txt' for hit in result['findings']))
        self.assertFalse(any(hit['path']=='.env' for hit in result['findings']))
        self.assertTrue(any(hit['scope']=='history' and hit['rule']=='secret_literal' for hit in result['findings']))

    def test_device_addresses_are_checked_but_documentation_loopback_and_versions_are_allowed(self):
        private=b'http://' + b'100.' + b'75.20.30:9000'
        result=self.inspect(private,'network.txt',context=audit.Context())
        self.assertTrue(any(hit['rule']=='device_address' for hit in result['findings']))
        (self.root/'network.txt').unlink()
        self.assertTrue(self.inspect(b'http://192.0.2.1:9000\nhttp://127.0.0.1:9000\nversion 10.12.0.36',context=audit.Context())['ok'])

    def test_unsupported_compression_and_host_context_read_error_are_blocking(self):
        self.assertTrue(any(hit['rule']=='archive_format_uninspectable' for hit in self.inspect(b'unknown','archive.7z')['findings']))
        scanner=audit.PrivacyAudit(audit.Context(source_errors=('secret_source_unreadable',)))
        self.assertFalse(scanner.report()['ok'])
        self.assertNotIn(str(self.root),json.dumps(scanner.report()))

    def test_crypto_library_private_key_delimiters_alone_are_not_credentials(self):
        begin=b'-----BEGIN '+b'RSA PRIVATE KEY-----';end=b'-----END '+b'RSA PRIVATE KEY-----'
        self.assertTrue(self.inspect(begin+b'\x00'+end,context=audit.Context())['ok'])
        result=self.inspect(begin+b'\n'+b'QUJD'*30+b'\n'+end,context=audit.Context())
        self.assertTrue(any(hit['rule']=='secret_format' for hit in result['findings']))

    def test_private_connection_env_addresses_accounts_and_overlay_dns_are_identity_needles(self):
        repo=self.root/'repo';repo.mkdir();self.git(repo,'init')
        target='100.'+'72.30.41';account='other-private-account'
        (repo/'.env').write_text('SSH_TARGET='+account+'@'+target+'\nAPI_URL=https://api.openai.com/v1\nCALLBACK_URL=http://127.0.0.1:8090\n')
        config=self.root/'config';config.mkdir();(config/'connection.env').write_text('REMOTE_HOST=edge-private.local\n')
        context=audit.load_context(repo,environ={'EFANTAS_CONFIG_DIR':str(config),'DEVICE_API_URL':'https://private-node.private-net.ts.net:8090','API_URL':'https://generativelanguage.googleapis.com/v1'},home=self.root/'home')
        self.assertIn(target.encode(),context.identities);self.assertIn(account.encode(),context.identities)
        self.assertIn(b'edge-private.local',context.identities);self.assertIn(b'private-node.private-net.ts.net',context.identities)
        for public in (b'api.openai.com',b'generativelanguage.googleapis.com',b'127.0.0.1'):self.assertNotIn(public,context.identities)
        scanner=audit.PrivacyAudit(context);scanner._tokens(target.encode(),'artifact','documented-example.txt')
        self.assertTrue(any(hit['rule']=='host_identity' for hit in scanner.report()['findings']))

    def test_connection_feature_flags_registry_names_and_settings_are_not_hostnames(self):
        repo=self.root/'repo';repo.mkdir();self.git(repo,'init')
        configured='100.'+'72.30.42';account='private-login-probe'
        environment={'EFANTAS_CONFIG_DIR':str(self.root/'config'),
                     'GSM_SKIP_SSH_AGENT_WORKAROUND':'FALSE',
                     'EFANTAS_DEVICE':'pc-local', 'REMOTE_MODE':'embedded',
                     'DEVICE_HOST_TIMEOUT':'180', 'REMOTE_PROVIDER':'cloud-provider',
                     'REMOTE_HOST_PATH':'/var/run/edge', 'SSH_FEATURE_FLAG':'on',
                     'SSH_REMOTE':account+'@'+configured,
                     'EFANTAS_JETSON':account+'@'+configured,
                     'DEVICE_HOSTS':'private-first.local,private-second.internal',
                     'SSH_LOGIN':account}
        context=audit.load_context(repo,environ=environment,home=self.root/'home')
        for setting in (b'FALSE',b'pc-local',b'embedded',b'180',b'cloud-provider',b'/var/run/edge',b'on'):
            self.assertNotIn(setting,context.identities)
        for private in (configured.encode(),account.encode(),b'private-first.local',b'private-second.internal'):
            self.assertIn(private,context.identities)
        scanner=audit.PrivacyAudit(context)
        scanner._tokens(b'FALSE pc-local embedded cloud-provider','artifact','configuration-example.txt')
        self.assertTrue(scanner.report()['ok'])
        scanner._tokens(configured.encode(),'artifact','configured-target.txt')
        self.assertTrue(any(hit['rule']=='host_identity' for hit in scanner.report()['findings']))


if __name__=='__main__': unittest.main()
