"""Actual registration handlers with synthetic HF metadata and temporary cards."""
import asyncio
import json


def seed_registration(fixture, *, writes=False):
    import model_test
    fixture.registration_enabled = True
    fixture.registration_response = None
    fixture.registration_sources = []
    fixture.registration_writes = writes
    fixture.registration_fetched_at = None
    fixture.registration_before_register = None
    fixture.registration_drop = False
    fixture.registration_lookup_response = None
    ops = fixture.ops

    def resolve(source, name, source_ref, body=None):
        # The server passes the whole request body too (local artifacts read it);
        # the synthetic HF source does not need it.
        fixture.registration_sources.append((source, name, source_ref))
        family = None if name == 'sample/new-family' else 'rtdetr'
        provenance = {'architectures': [], 'last_modified': 'fixture'}
        if fixture.registration_fetched_at is not None:
            provenance['fetched_at'] = fixture.registration_fetched_at
        return ops.R.new_card(source='hf', name=name, license='mit', family=family,
                              task='object-detection' if family else None,
                              classes=['leaf'] if family else None,
                              provenance=provenance)

    ops._resolve_source = resolve
    # check_card's local field checks remain real; remote configuration is a fixture.
    model_test.check_hf = lambda _card: []


async def registration_app(fixture, scope, receive, send):
    prepare = scope['path'].endswith('/prepare')
    lookup = scope['method'] == 'GET'
    override = fixture.registration_response if prepare else fixture.registration_lookup_response if lookup else None
    if override:
        status, value, delay = override
        if delay:
            await asyncio.sleep(delay)
        if status is not None:
            await send({'type': 'http.response.start', 'status': status,
                        'headers': [(b'content-type', b'application/json')]})
            await send({'type': 'http.response.body', 'body': json.dumps(value).encode()})
            return
    if not prepare and not lookup:
        if fixture.registration_before_register:
            fixture.registration_before_register()
        if fixture.registration_drop:
            async def discard(_packet):
                pass
            await fixture.ops.app(scope, receive, discard)
            await send({'type': 'http.response.start', 'status': 502,
                        'headers': [(b'content-type', b'application/json')]})
            await send({'type': 'http.response.body', 'body': b'{"error":"synthetic lost registration reply"}'})
            return
    await fixture.ops.app(scope, receive, send)
