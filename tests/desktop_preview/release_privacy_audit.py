#!/usr/bin/env python3
"""Independent, fail-closed repository and distribution privacy audit.

Only the standard library is required. Target code is never executed. Current
credential values are held in memory; reports contain only rules, relative
locations and counts. Archive expansion, reads and recursion are bounded.
"""
from __future__ import annotations

import argparse
from collections import deque
from dataclasses import dataclass, field
import getpass
import gzip
import io
import ipaddress
import json
import marshal
import os
from pathlib import Path, PurePosixPath
import re
import socket
import struct
import subprocess
import tarfile
from typing import BinaryIO
from urllib.parse import urlsplit
import zipfile
import zlib


CHUNK = 1024 * 1024
MEMORY_LIMIT = 96 * 1024 * 1024
TABLE_LIMIT = 8 * 1024 * 1024
SECRET_NAME = re.compile(r'KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL', re.I)
CONNECTION_NAME = re.compile(r'SSH|REMOTE|EDGE|DEVICE|JETSON|PC_IP|CALLBACK|API_URL', re.I)
CONNECTION_FIELD = re.compile(r'(?:HOSTS?|IPS?|URLS?|ADDR(?:ESS(?:ES)?)?|TARGETS?|LOGINS?|REMOTE|USERS?|USERNAME|ACCOUNTS?)$', re.I)
NON_CONNECTION_FIELD = re.compile(r'(?:^|_)(?:SKIP|ENABLE(?:D)?|DISABLE(?:D)?|MODE|FEATURE|FLAG|TIMEOUT|TOKEN|KEY|SECRET|PASSWORD|PATH|DIR|FILE|PROVIDER|PORT|MODEL|WORKAROUND)(?:_|$)', re.I)
BOOLEAN_VALUE = re.compile(r'^(?:true|false|yes|no|on|off|enabled|disabled|none|null|0|1)$', re.I)
PLACEHOLDER = re.compile(r'^(?:\$\{|<|\.{3}|(?:your|example|dummy|fake|fixture|synthetic|placeholder|changeme)[_-])|^(?:x{8,}|0{8,})$', re.I)
TOKEN_SHAPES = (
    re.compile(rb'(?<![\w-])sk-(?:(?:proj|svcacct|admin|ant(?:-api\d+)?)-)?[A-Za-z0-9_-]{24,}'),
    re.compile(rb'\b(?:hf_[A-Za-z0-9]{30,}|AIza[A-Za-z0-9_-]{35}|AKIA[A-Z0-9]{16})\b'),
    re.compile(rb'\b(?:github_pat_[A-Za-z0-9_]{50,}|gh[pousr]_[A-Za-z0-9]{36,}|xox[baprs]-[A-Za-z0-9-]{24,})\b'),
    re.compile(rb'-----BEGIN ((?:[A-Z]+ )?PRIVATE KEY)-----\s+[A-Za-z0-9+/=\r\n\t ]{64,}-----END \1-----'),
)
TOKEN_PREFIXES = ((b'sk-',), (b'hf_', b'AIza', b'AKIA'),
                  (b'github_pat_', b'ghp_', b'gho_', b'ghu_', b'ghs_', b'ghr_', b'xox'), (b'-----BEGIN ',))
IPV4 = re.compile(rb'(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])')
IPV6 = re.compile(rb'(?<![\w:])f[cd][0-9a-fA-F]{2}(?::[0-9a-fA-F]*){2,}(?![\w:])')
NETWORK_CONTEXT = re.compile(rb'://|\b(?:host|address|server|device|ssh|ip)\b|@|:\d{2,5}\b', re.I)
INTERNAL_MARKERS = (b'docs' + b'/collaboration', b'tiered_' + b'orchestration_',
                    b'Project_' + b'Efantas_codex', b'Jetson' + b'_workspace')
PAYLOAD_MARKER = b'\n__EFANTAS_PAYLOAD__\n'
COOKIE_MAGIC = b'MEI\x0c\x0b\x0a\x0b\x0e'
COOKIE_FORMAT = '!8sIIII64s'
TOC_FORMAT = '!IIIIBc'
COPYRIGHT = re.compile(rb'^Copyright (?:\(c\) )?\d{4}(?:[-\xe2\x80\x93]+\d{4})? .+$')


class AuditError(Exception):
    """No exception text from a target is placed in a report."""


@dataclass
class Context:
    secrets: tuple[bytes, ...] = ()
    identities: tuple[bytes, ...] = ()
    notice_line: bytes | None = None
    source_errors: tuple[str, ...] = ()


def _git(repo: Path, *args: str) -> bytes:
    try:
        result = subprocess.run(['git', '-C', str(repo), *args], stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, timeout=120, check=True)
    except (OSError, subprocess.SubprocessError) as error:
        raise AuditError('repository_metadata_unavailable') from error
    if len(result.stdout) > 64 * 1024 * 1024:
        raise AuditError('repository_metadata_limit')
    return result.stdout


def load_context(repo: Path, *, environ=None, home: Path | None = None) -> Context:
    """Read host state independently of the server export scanner."""
    environment = dict(os.environ if environ is None else environ)
    home = Path.home() if home is None else home
    errors = []
    candidates = [repo / '.env']
    try:
        common = Path(os.fsdecode(_git(repo, 'rev-parse', '--git-common-dir').strip()))
        candidates.append((common if common.is_absolute() else repo / common).resolve().parent / '.env')
    except AuditError:
        errors.append('repository_metadata_unavailable')
    config = Path(environment.get('EFANTAS_CONFIG_DIR') or Path(environment.get('XDG_CONFIG_HOME') or home / '.config') / 'efantas')
    try:
        if config.exists():
            candidates.extend(sorted(config.glob('*.env')))
            candidates.extend(sorted(config.glob('*.token')))
    except OSError:
        errors.append('secret_source_unreadable')
    values = set()
    connection_identities = set()
    def add_connection_identity(name, value):
        if not CONNECTION_NAME.search(name) or NON_CONNECTION_FIELD.search(name): return
        value = value.strip()
        if not value or value.startswith(('${', '<', '/', '~')) or BOOLEAN_VALUE.fullmatch(value): return
        field = CONNECTION_FIELD.search(name)
        # Legacy aliases may contain user@host or a private address. A device
        # registry name and an SSH feature flag are not connection identities.
        explicit_address = '://' in value or '@' in value
        try: ipaddress.ip_address(value); explicit_address = True
        except ValueError: pass
        if not field and not explicit_address: return
        if re.search(r'(?:USER|ACCOUNT)(?:NAME)?$|LOGIN$', name, re.I) and '@' not in value and '://' not in value:
            if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.-]{1,63}\$?', value): connection_identities.add(value)
            return
        if re.search(r'(?:HOSTS|IPS|URLS|ADDRESSES|TARGETS|USERS|ACCOUNTS)$', name, re.I):
            singular = name[:-2] if name.upper().endswith('ADDRESSES') else name[:-1]
            for item in re.split(r'[,;\s]+', value):
                if item: add_connection_identity(singular, item)
            return
        try:
            parsed = urlsplit(value if '://' in value else 'ssh://'+value)
            host = parsed.hostname
            if not host: return
            if parsed.username and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_.-]{1,63}\$?', parsed.username):
                connection_identities.add(parsed.username)
            try:
                address = ipaddress.ip_address(host)
                networks = tuple(ipaddress.ip_network(item) for item in ((0x0A000000, 8), (0xAC100000, 12), (0xC0A80000, 16), (0x64400000, 10)))
                private = (address.version == 4 and any(address in network for network in networks)) or (address.version == 6 and address.is_private and not address.is_loopback and not address.is_unspecified)
                if private: connection_identities.add(host)
            except ValueError:
                # Single-label, local DNS and overlay names identify private
                # targets. Public provider domains are intentionally excluded.
                if re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]{1,252}', host) and ('.' not in host or host.endswith(('.local', '.lan', '.internal', '.ts.net'))):
                    connection_identities.add(host)
        except ValueError:
            return
    def add_secret(value):
        value = value.strip().strip('\"\'')
        if not value or value in ('...', 'your_key_here', 'your_api_key', 'changeme') or value.startswith(('${', '<', '/', '~')):
            return
        if len(value.encode('utf-8')) > 65536:
            errors.append('secret_value_limit'); return
        if len(value) >= 4:
            values.add(value.encode('utf-8'))
    for file in dict.fromkeys(candidates):
        try:
            if not file.exists(): continue
            with file.open('rb') as stream: data = stream.read(512 * 1024 + 1)
            if len(data) > 512 * 1024: errors.append('secret_source_limit'); continue
            text = data.decode('utf-8', 'strict')
        except (OSError, UnicodeError):
            errors.append('secret_source_unreadable'); continue
        if file.suffix == '.token':
            add_secret(text); continue
        for line in text.splitlines():
            match = re.fullmatch(r'\s*(?:export\s+)?([A-Za-z_]\w*)\s*=\s*(.*?)\s*', line)
            if match:
                quoted = re.fullmatch(r'''(['"])(.*?)\1\s*(?:#.*)?''', match[2])
                parsed_value = quoted[2] if quoted else re.split(r'\s+#', match[2], maxsplit=1)[0]
                add_connection_identity(match[1], parsed_value)
                if SECRET_NAME.search(match[1]) and not match[1].upper().endswith(('_FILE', '_PATH', '_DIR')):
                    add_secret(parsed_value)
    for name, value in environment.items():
        add_connection_identity(name, value)
        if SECRET_NAME.search(name) and not name.upper().endswith(('_FILE', '_PATH', '_DIR')):
            add_secret(value)

    identities = {getpass.getuser(), str(home), socket.gethostname()} | connection_identities
    for setting in ('user.name', 'user.email'):
        try:
            identities.add(os.fsdecode(_git(repo, 'config', '--get', setting).strip()))
        except AuditError:
            pass  # A missing optional git identity is not a read failure.
    try:
        result = subprocess.run(['hostname', '-I'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=3, check=False)
        identities.update(result.stdout.decode('ascii', 'ignore').split())
    except (OSError, subprocess.SubprocessError):
        pass  # Static and generic address checks remain active.
    deployment_dir = repo / 'deploy' / 'pc_tools' / 'registry' / 'deployments'
    try:
        for file in deployment_dir.glob('*.json'):
            with file.open('rb') as stream: data = stream.read(1024 * 1024 + 1)
            if len(data) > 1024 * 1024: errors.append('identity_source_limit'); continue
            value = json.loads(data)
            if not isinstance(value, dict): raise TypeError
            host = value.get('host')
            if isinstance(host, str): identities.update(part for part in re.split(r'[@:]', host) if len(part) >= 3)
    except (OSError, ValueError, TypeError):
        errors.append('identity_source_unreadable')
    filtered = set()
    for value in identities:
        if len(value) < 3 or value in ('local', 'localhost'): continue
        try:
            address = ipaddress.ip_address(value)
            if address.is_loopback or address.is_unspecified: continue
        except ValueError:
            pass
        filtered.add(value.encode('utf-8'))
    notice_line = None
    template = repo / 'deploy' / 'pc_tools' / 'public_templates' / 'NOTICE'
    try:
        if template.exists():
            with template.open('rb') as stream: data = stream.read(64 * 1024 + 1)
            if len(data) > 64 * 1024: errors.append('notice_source_limit')
            else:
                matches = [line.strip() for line in data.splitlines() if COPYRIGHT.fullmatch(line.strip())]
                if len(matches) == 1: notice_line = matches[0]
                else: errors.append('notice_holder_uninspectable')
    except OSError:
        errors.append('notice_source_unreadable')
    return Context(tuple(sorted(values)), tuple(sorted(filtered)), notice_line, tuple(set(errors)))


@dataclass
class Limits:
    total_bytes: int = 12 * 1024 * 1024 * 1024
    files: int = 100000
    depth: int = 8
    memory: int = MEMORY_LIMIT


class _Range(io.RawIOBase):
    def __init__(self, stream, start, length): self.stream, self.start, self.length, self.position = stream, start, length, 0
    def readable(self): return True
    def seekable(self): return True
    def tell(self): return self.position
    def seek(self, offset, whence=0):
        position = offset if whence == 0 else self.position + offset if whence == 1 else self.length + offset
        if not 0 <= position <= self.length: raise AuditError('archive_offset_invalid')
        self.position = position; return position
    def read(self, size=-1):
        size = self.length - self.position if size < 0 else min(size, self.length - self.position)
        self.stream.seek(self.start + self.position)
        data = self.stream.read(size); self.position += len(data); return data


class PrivacyAudit:
    def __init__(self, context: Context, limits: Limits | None = None):
        self.context, self.limits = context, limits or Limits()
        self.hits = {}
        self._halted = False
        self.stats = {'repo_files': 0, 'artifact_files': 0, 'archive_entries': 0,
                      'pyinstaller_entries': 0, 'pyz_entries': 0, 'history_blobs': 0, 'bytes': 0}
        self._secret_needles = set(context.secrets)
        self._identity_needles = set(context.identities)
        for collection in (self._secret_needles, self._identity_needles):
            for value in list(collection):
                decoded = value.decode('utf-8', 'strict')
                collection.add(decoded.encode('utf-16le'))
                escaped = json.dumps(decoded, ensure_ascii=True)[1:-1].encode('ascii')
                collection.add(escaped)
        self.overlap = max([1024, *(len(value) + 2 for value in self._secret_needles | self._identity_needles)])
        for error in context.source_errors: self.flag('inputs', error, 'host_context')

    def safe_path(self, value):
        value = str(value).replace('\\', '/')
        for sensitive in sorted(self.context.secrets + self.context.identities, key=len, reverse=True):
            value = value.replace(sensitive.decode('utf-8'), '<redacted>')
        for pattern in TOKEN_SHAPES:
            value = pattern.sub(b'<redacted>', value.encode('utf-8')).decode('utf-8')
        value = IPV4.sub(b'<address>', value.encode('utf-8')).decode('utf-8')
        return re.sub(r'[\x00-\x1f\x7f]', '?', value)[:1600]

    def flag(self, scope, rule, path):
        key = (scope, rule, self.safe_path(path))
        self.hits[key] = {'scope': scope, 'rule': rule, 'path': key[2], 'count': 1}

    def _charge(self, amount):
        self.stats['bytes'] += amount
        if self.stats['bytes'] > self.limits.total_bytes: raise AuditError('inspection_byte_limit')

    def _entry(self, kind):
        self.stats[kind] += 1
        if sum(value for key, value in self.stats.items() if key != 'bytes') > self.limits.files:
            raise AuditError('inspection_file_limit')

    @staticmethod
    def _internal_path(path):
        parts = PurePosixPath(path.replace('\\', '/')).parts
        if any(part in {'legacy', 'TODO.md', 'PROJECT_HISTORY.md'} for part in parts): return True
        text = '/'.join(parts)
        return any(marker.decode() in text for marker in INTERNAL_MARKERS) or any(
            ('pc_tools/' + name + '/') in text + '/' for name in ('checks', 'registry'))

    def _tokens(self, data, scope, path):
        if any(value in data for value in self._secret_needles): self.flag(scope, 'secret_literal', path)
        for pattern, prefixes in zip(TOKEN_SHAPES, TOKEN_PREFIXES):
            if not any(prefix in data for prefix in prefixes): continue
            if any(not PLACEHOLDER.search(match[0].decode('ascii', 'ignore')) for match in pattern.finditer(data)):
                self.flag(scope, 'secret_format', path)
        if scope != 'artifact': return
        if self._internal_path(path): self.flag(scope, 'internal_path', path)
        if any(marker in data for marker in INTERNAL_MARKERS): self.flag(scope, 'internal_content', path)
        identity_data = data
        if PurePosixPath(path.split('!')[-1]).name == 'NOTICE' and self.context.notice_line:
            identity_data = b'\n'.join(line for line in data.splitlines() if line.rstrip(b'\r') != self.context.notice_line)
        binary = b'\0' in data[:4096]
        for value in self._identity_needles:
            if len(value) < 4: continue
            if value not in identity_data: continue
            if binary and len(value) >= 5:
                found = value in identity_data
            elif re.fullmatch(rb'[A-Za-z0-9_-]+', value):
                found = re.search(rb'(?<![A-Za-z0-9])' + re.escape(value) + rb'(?![A-Za-z0-9])', identity_data)
            else:
                found = value in identity_data
            if found: self.flag(scope, 'host_identity', path)
        ipv4_candidates = IPV4.finditer(data) if any(prefix in data for prefix in (b'10.', b'100.', b'172.', b'192.168.')) else ()
        for match in ipv4_candidates:
            try: address = ipaddress.ip_address(match[0].decode('ascii'))
            except ValueError: continue
            if not (address in ipaddress.ip_network('10.0.0.0/8') or address in ipaddress.ip_network('172.16.0.0/12') or
                    address in ipaddress.ip_network('192.168.0.0/16') or address in ipaddress.ip_network((0x64400000, 10))): continue  # RFC 6598 shared space.
            line_start = data.rfind(b'\n', max(0, match.start()-256), match.start())
            line_end = data.find(b'\n', match.end(), match.end()+256)
            context = data[max(0, line_start, match.start()-256):line_end if line_end >= 0 else match.end()+256]
            if NETWORK_CONTEXT.search(context): self.flag(scope, 'device_address', path)
        if any(IPV6.finditer(data)): self.flag(scope, 'device_address', path)

    def _inspect(self, stream: BinaryIO, path: str, scope: str, depth=0, *, direct=False):
        if depth > self.limits.depth: raise AuditError('archive_recursion_limit')
        first = stream.read(CHUNK); self._charge(len(first))
        if scope == 'artifact' and self._internal_path(path): self.flag(scope, 'internal_path', path)
        suffix = path.split('!')[-1].lower()
        if suffix.endswith(('.7z', '.rar', '.xz', '.bz2', '.zst')):
            raise AuditError('archive_format_uninspectable')
        archive_candidate = first.startswith((b'PK\x03\x04', b'\x1f\x8b', b'PYZ\x00')) or first[257:263] in (b'ustar\x00', b'ustar ') or suffix.endswith(('.zip', '.tar', '.tgz', '.tar.gz', '.run', '.pyz', '.pkg'))
        executable = first.startswith((b'\x7fELF', b'MZ')) or suffix.endswith('.pkg')
        saved = bytearray(first) if archive_candidate and not direct else None
        tail = deque([first]) if executable and not direct else None
        tail_length = len(first) if tail is not None else 0
        cookie = COOKIE_MAGIC in first
        previous = b''
        block = first
        while block:
            self._tokens(previous + block, scope, path)
            previous = (previous + block)[-self.overlap:]
            block = stream.read(CHUNK)
            if not block: break
            self._charge(len(block)); cookie = cookie or COOKIE_MAGIC in previous + block
            if saved is not None:
                if len(saved) + len(block) > self.limits.memory: raise AuditError('nested_archive_memory_limit')
                saved.extend(block)
            if tail is not None:
                tail.append(block); tail_length += len(block)
                while tail_length > self.limits.memory and len(tail) > 1: tail_length -= len(tail.popleft())
        if not first: return
        if direct:
            stream.seek(0); inspectable = stream
        elif saved is not None:
            inspectable = io.BytesIO(saved)
        elif cookie and tail is not None:
            inspectable = io.BytesIO(b''.join(tail))
        else: return
        if first.startswith(b'PK\x03\x04') or suffix.endswith('.zip'):
            self._zip(inspectable, path, scope, depth)
        elif suffix.endswith('.run'):
            inspectable.seek(0); header = inspectable.read(64*1024)
            marker = header.find(PAYLOAD_MARKER)
            if marker < 0: raise AuditError('installer_payload_uninspectable')
            inspectable.seek(0, 2); size = inspectable.tell()
            self._tar(_Range(inspectable, marker+len(PAYLOAD_MARKER), size-marker-len(PAYLOAD_MARKER)), path, scope, depth)
        elif first.startswith(b'PYZ\x00'):
            self._pyz(inspectable, path, scope, depth)
        elif first[257:263] in (b'ustar\x00', b'ustar ') or suffix.endswith(('.tar', '.tgz', '.tar.gz')):
            self._tar(inspectable, path, scope, depth)
        elif first.startswith(b'\x1f\x8b'):
            inspectable.seek(0)
            try:
                with gzip.GzipFile(fileobj=inspectable) as expanded:
                    self._inspect(expanded, path+'!gzip', scope, depth+1)
            except (OSError, EOFError, zlib.error) as error: raise AuditError('gzip_uninspectable') from error
        elif cookie:
            self._carchive(inspectable, path, scope, depth)
        elif suffix.endswith(('.pyz', '.pkg')):
            raise AuditError('executable_archive_uninspectable')

    def _member_path(self, parent, name):
        parts = PurePosixPath(name.replace('\\', '/')).parts
        if not parts or any(part in ('..', '') for part in parts) or name.startswith(('/', '\\')) or re.match(r'^[A-Za-z]:', name):
            raise AuditError('archive_path_invalid')
        return parent + '!' + name

    def _zip(self, stream, path, scope, depth):
        try:
            with zipfile.ZipFile(stream) as archive:
                for info in archive.infolist():
                    if info.is_dir(): continue
                    self._entry('archive_entries'); child = self._member_path(path, info.filename)
                    if info.flag_bits & 1: raise AuditError('encrypted_archive_uninspectable')
                    if info.file_size > self.limits.total_bytes: raise AuditError('archive_member_limit')
                    with archive.open(info) as member: self._inspect(member, child, scope, depth+1)
        except (OSError, zipfile.BadZipFile, RuntimeError, EOFError) as error: raise AuditError('zip_uninspectable') from error

    def _tar(self, stream, path, scope, depth):
        try:
            stream.seek(0)
            with tarfile.open(fileobj=stream, mode='r|*') as archive:
                for info in archive:
                    child = self._member_path(path, info.name)
                    if info.isdir(): continue
                    self._entry('archive_entries')
                    if info.issym() or info.islnk():
                        self._tokens(info.linkname.encode(), scope, child)
                        if info.linkname.startswith(('/', '\\')) or '..' in PurePosixPath(info.linkname).parts:
                            raise AuditError('archive_link_uninspectable')
                        continue
                    if not info.isfile(): raise AuditError('archive_special_member_uninspectable')
                    if info.size > self.limits.total_bytes: raise AuditError('archive_member_limit')
                    member = archive.extractfile(info)
                    if member is None: raise AuditError('archive_member_unreadable')
                    with member: self._inspect(member, child, scope, depth+1)
        except (OSError, tarfile.TarError, EOFError) as error: raise AuditError('tar_uninspectable') from error

    def _inflate(self, raw):
        decompressor = zlib.decompressobj(); result = bytearray()
        for start in range(0, len(raw), CHUNK):
            block = raw[start:start+CHUNK]
            while block:
                expanded = decompressor.decompress(block, min(CHUNK, self.limits.memory-len(result)+1))
                result.extend(expanded)
                if len(result) > self.limits.memory: raise AuditError('compressed_member_memory_limit')
                block = decompressor.unconsumed_tail
        result.extend(decompressor.flush())
        if len(result) > self.limits.memory or not decompressor.eof or decompressor.unused_data:
            raise AuditError('compressed_member_uninspectable')
        return bytes(result)

    def _carchive(self, stream, path, scope, depth):
        stream.seek(0, 2); size = stream.tell(); remaining = size; found = -1
        while remaining:
            start = max(0, remaining-64*1024); stream.seek(start); block = stream.read(remaining-start)
            index = block.rfind(COOKIE_MAGIC)
            if index >= 0: found = start+index; break
            remaining = start+len(COOKIE_MAGIC)-1 if start else 0
        cookie_size = struct.calcsize(COOKIE_FORMAT)
        if found < 0 or found+cookie_size > size: raise AuditError('carchive_cookie_invalid')
        stream.seek(found); magic, length, offset, toc_size, _python, library = struct.unpack(COOKIE_FORMAT, stream.read(cookie_size))
        archive_end = found+cookie_size; archive_start = archive_end-length
        if magic != COOKIE_MAGIC or archive_start < 0 or toc_size > TABLE_LIMIT or offset+toc_size > length-cookie_size or not library.strip(b'\0'):
            raise AuditError('carchive_bounds_invalid')
        stream.seek(archive_start+offset); table = stream.read(toc_size)
        if len(table) != toc_size: raise AuditError('carchive_table_unreadable')
        position = 0; seen = set(); fixed = struct.calcsize(TOC_FORMAT)
        while position < len(table):
            if position+fixed > len(table): raise AuditError('carchive_table_invalid')
            entry_size, data_offset, data_length, original_length, compression, kind = struct.unpack(TOC_FORMAT, table[position:position+fixed])
            if entry_size < fixed+1 or position+entry_size > len(table) or entry_size > 4096 or compression not in (0, 1):
                raise AuditError('carchive_entry_invalid')
            try: name = table[position+fixed:position+entry_size].rstrip(b'\0').decode('utf-8', 'strict')
            except UnicodeError as error: raise AuditError('carchive_name_invalid') from error
            position += entry_size; self._entry('pyinstaller_entries')
            child = self._member_path(path, name)
            if kind == b'o': self._tokens(name.encode(), scope, child); continue
            if name in seen or data_offset+data_length > offset or data_length > self.limits.memory or original_length > self.limits.memory:
                raise AuditError('carchive_member_bounds_invalid')
            seen.add(name); stream.seek(archive_start+data_offset); raw = stream.read(data_length)
            if len(raw) != data_length: raise AuditError('carchive_member_unreadable')
            try: data = self._inflate(raw) if compression else raw
            except zlib.error as error: raise AuditError('carchive_zlib_uninspectable') from error
            if len(data) != original_length: raise AuditError('carchive_member_length_invalid')
            self._inspect(io.BytesIO(data), child, scope, depth+1, direct=True)

    def _pyz(self, stream, path, scope, depth):
        stream.seek(0, 2); size = stream.tell(); stream.seek(0); header = stream.read(12)
        if len(header) != 12 or header[:4] != b'PYZ\x00': raise AuditError('pyz_header_invalid')
        offset = struct.unpack('!i', header[8:12])[0]
        if not 12 <= offset <= size or size-offset > TABLE_LIMIT: raise AuditError('pyz_table_bounds_invalid')
        stream.seek(offset)
        try: table = marshal.loads(stream.read(size-offset))
        except (ValueError, EOFError, TypeError) as error: raise AuditError('pyz_table_uninspectable') from error
        # Unmarshal metadata only. Executable marshal entries remain raw bytes.
        if isinstance(table, list):
            if any(not isinstance(row, tuple) or len(row) != 2 for row in table): raise AuditError('pyz_table_invalid')
            table = dict(table)
        if not isinstance(table, dict) or len(table) > self.limits.files: raise AuditError('pyz_table_invalid')
        for name, entry in table.items():
            if not isinstance(name, str) or not isinstance(entry, tuple) or len(entry) != 3 or any(type(value) is not int for value in entry):
                raise AuditError('pyz_entry_invalid')
            self._entry('pyz_entries'); child = self._member_path(path, name)
            kind, start, length = entry
            if kind == 3: continue  # Namespace packages carry no executable data.
            if kind not in (0, 1, 2) or start < 12 or start+length > offset or length > self.limits.memory:
                raise AuditError('pyz_member_bounds_invalid')
            stream.seek(start); raw = stream.read(length)
            if len(raw) != length: raise AuditError('pyz_member_unreadable')
            try: expanded = self._inflate(raw)
            except zlib.error as error: raise AuditError('pyz_zlib_uninspectable') from error
            self._inspect(io.BytesIO(expanded), child, scope, depth+1, direct=True)

    def file(self, root, path, scope):
        relative = path.relative_to(root).as_posix()
        try:
            self._entry('repo_files' if scope == 'repo' else 'artifact_files')
            if scope == 'artifact' and self._internal_path(relative): self.flag(scope, 'internal_path', relative)
            if path.is_symlink():
                target = os.readlink(path); self._tokens(target.encode(), scope, relative)
                resolved = path.resolve(strict=True)
                if not resolved.is_relative_to(root.resolve()): raise AuditError('file_link_outside_root')
                return  # The contained target is audited separately.
            with path.open('rb') as stream: self._inspect(stream, relative, scope, direct=True)
        except (AuditError, OSError, ValueError, struct.error, RecursionError) as error:
            self.flag(scope, str(error) if isinstance(error, AuditError) else 'file_uninspectable', relative)
            if isinstance(error, AuditError) and str(error).startswith('inspection_'): self._halted = True

    def repository(self, repo):
        try:
            names = _git(repo, 'ls-files', '--cached', '--others', '--exclude-standard', '-z')
            for name in sorted(set(names.split(b'\0')) - {b''}):
                if self._halted: break
                relative = os.fsdecode(name); path = repo / relative
                if not path.resolve(strict=False).is_relative_to(repo.resolve()):
                    self.flag('repo', 'repository_path_invalid', relative); continue
                self.file(repo, path, 'repo')
        except (AuditError, OSError) as error:
            self.flag('repo', str(error) if isinstance(error, AuditError) else 'repository_uninspectable', 'git_index')

    def history(self, repo):
        try:
            objects = sorted({line.split(b' ', 1)[0] for line in _git(repo, 'rev-list', '--objects', '--all').splitlines()})
            if len(objects) > self.limits.files: raise AuditError('history_object_limit')
            result = subprocess.run(['git', '-C', str(repo), 'cat-file', '--batch-check'], input=b'\n'.join(objects)+b'\n',
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=120, check=True)
            for line in result.stdout.splitlines():
                parts = line.split()
                if len(parts) != 3: raise AuditError('history_object_uninspectable')
                if parts[1] != b'blob': continue
                oid = parts[0].decode('ascii'); self._entry('history_blobs')
                if not re.fullmatch(r'[0-9a-f]{40,64}', oid): raise AuditError('history_object_invalid')
                process = subprocess.Popen(['git', '-C', str(repo), 'cat-file', 'blob', oid], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                try:
                    self._inspect(process.stdout, 'git-object/'+oid, 'history')
                finally:
                    process.stdout.close()
                    try: return_code = process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.terminate(); process.wait(timeout=10); raise AuditError('history_blob_timeout')
                if return_code != 0: self.flag('history', 'history_blob_uninspectable', 'git-object/'+oid)
        except (AuditError, OSError, subprocess.SubprocessError) as error:
            self.flag('history', str(error) if isinstance(error, AuditError) else 'history_uninspectable', 'git_objects')

    def artifact(self, root):
        if not root.is_dir(): self.flag('artifact', 'artifact_directory_unreadable', 'artifact'); return
        try:
            for directory, directories, files in os.walk(root, followlinks=False, onerror=lambda _: (_ for _ in ()).throw(AuditError('artifact_walk_unreadable'))):
                if self._halted: break
                for name in sorted(directories):
                    path = Path(directory) / name
                    if path.is_symlink(): self.flag('artifact', 'directory_link_uninspectable', path.relative_to(root))
                for name in sorted(files):
                    if self._halted: break
                    self.file(root, Path(directory) / name, 'artifact')
        except (AuditError, OSError) as error:
            self.flag('artifact', str(error) if isinstance(error, AuditError) else 'artifact_uninspectable', 'artifact')

    def report(self):
        findings = sorted(self.hits.values(), key=lambda value: (value['scope'], value['path'], value['rule']))
        return {'schema': 'efantas.release_privacy/v1', 'ok': not findings, 'findings': findings,
                'blocking': len(findings), 'inspected': self.stats,
                'context': {'secret_values': len(self.context.secrets), 'identity_values': len(self.context.identities)},
                'count_meaning': 'Each finding is one scope/rule/relative-location pair.'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', required=True, type=Path)
    parser.add_argument('--artifact', type=Path)
    parser.add_argument('--history', action='store_true')
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args(argv)
    repo = args.repo.resolve()
    audit = PrivacyAudit(load_context(repo))
    audit.repository(repo)
    if args.history: audit.history(repo)
    if args.artifact: audit.artifact(args.artifact.resolve())
    report = audit.report()
    try:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    except OSError:
        print(json.dumps({'ok': False, 'rule': 'report_write_failed'})); return 2
    print(json.dumps({'ok': report['ok'], 'blocking': report['blocking'], 'inspected': report['inspected']}))
    return 0 if report['ok'] else 1


if __name__ == '__main__': raise SystemExit(main())
