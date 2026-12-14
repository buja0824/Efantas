"""Synthetic stdio server for desktop tests; no imports from runtime/model code."""
import json
import os
import sys

for line in sys.stdin:
    msg = json.loads(line)
    if 'id' not in msg:
        continue
    method = msg['method']
    if method == 'initialize':
        result = {'protocolVersion': '2025-03-26', 'capabilities': {'tools': {}}, 'serverInfo': {'name': 'fixture', 'version': '1'}}
    elif method == 'tools/list':
        result = {'tools': [{'name': name, 'inputSchema': {'type': 'object'}} for name in ('get_status', 'query_logs', 'get_stats', 'confirm', 'stop_search', 'shell')]}
    else:
        assert msg['params']['name'] in ('get_status', 'query_logs', 'get_stats')
        assert os.environ['EFANTAS_MCP_WRITE'] == 'off'
        assert 'OPENAI_API_KEY' not in os.environ
        assert 'ANTHROPIC_API_KEY' not in os.environ
        result = {'content': [{'type': 'text', 'text': json.dumps({'search': 'stopped', 'arguments': msg['params']['arguments'], 'write': 'off'})}]}
    print(json.dumps({'jsonrpc': '2.0', 'id': msg['id'], 'result': result}), flush=True)
