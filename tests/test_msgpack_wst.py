from __future__ import absolute_import
from functools import partial
import json

import pytest
import responses

from gisce import MsgPackClientWst, MsgPackTransactionCloseError, connect


URL = 'http://localhost:8068'
AUTH = ['db', 'token', 'secret']
TID = '123456789012345'


def decode_json(body):
    return json.loads(body.decode('utf-8'))


@pytest.mark.parametrize('content_type', ['json', 'msgpack'])
@responses.activate
def test_model_calls_follow_the_active_transaction(content_type):
    if content_type == 'msgpack':
        msgpack = pytest.importorskip('msgpack')
        encode = msgpack.packb
        decode = partial(msgpack.unpackb, raw=False)
    else:
        encode = json.dumps
        decode = decode_json

    def mock_response(service, result):
        responses.add(
            responses.POST, URL + '/' + service, body=encode(result),
            content_type='application/' + content_type,
        )

    mock_response('object', ['res.users'])
    mock_response('object', {'name': {'type': 'char'}})
    mock_response('ws_transaction', TID)
    mock_response('ws_transaction', True)
    mock_response('ws_transaction', True)
    mock_response('ws_transaction', False)
    mock_response('object', [{'name': 'New name'}])

    client = connect(
        'http+msgpack-wst://localhost:8068', database='db', token='secret',
        content_type=content_type,
    )
    assert isinstance(client, MsgPackClientWst)
    users = client.model('res.users')
    with client as transaction:
        assert transaction is client
        assert client.tid == TID
        assert users.write([1], {'name': 'New name'}, context={'lang': 'ca_ES'})

    assert client.tid is None
    assert users.read([1], ['name']) == [{'name': 'New name'}]
    assert [
        (call.request.url, call.request.headers['Content-Type'],
         decode(call.request.body))
        for call in responses.calls
    ] == [
        (URL + '/' + service, 'application/' + content_type,
         [method] + AUTH + args)
        for service, method, args in [
            ('object', 'obj_list', []),
            ('object', 'execute', ['res.users', 'fields_get']),
            ('ws_transaction', 'begin', []),
            ('ws_transaction', 'execute', [
                TID, 'res.users', 'write', [1], {'name': 'New name'},
                {'lang': 'ca_ES'},
            ]),
            ('ws_transaction', 'commit', [TID]),
            ('ws_transaction', 'close_connection', [TID]),
            ('object', 'execute', [
                'res.users', 'read', [1], ['name'], None, '_classic_read',
            ]),
        ]
    ]


@pytest.mark.parametrize('failures', [
    ('write',),
    ('commit',),
    ('write', 'close_connection'),
    ('commit', 'close_connection'),
    ('write', 'rollback', 'close_connection'),
])
@responses.activate
def test_transaction_cleanup_preserves_the_primary_rpc_error(failures, caplog):
    responses.add(responses.POST, URL + '/object', json=['res.users'])
    transaction_url = URL + '/ws_transaction'
    responses.add(responses.POST, transaction_url, json=TID)
    responses.add(responses.POST, transaction_url, json={'name': {'type': 'char'}})

    primary = failures[0]
    finish = 'rollback' if primary == 'write' else 'commit'
    for operation in ('write', finish, 'close_connection'):
        if operation in failures:
            responses.add(responses.POST, transaction_url, status=210,
                          json={'exception': '{} failed'.format(operation)})
        else:
            responses.add(responses.POST, transaction_url, json=True)

    client = MsgPackClientWst(URL, database='db', token='secret')
    with pytest.raises(Exception, match='^{} failed$'.format(primary)):
        with client:
            client.model('res.users').write([1], {'name': 'New name'})

    if 'close_connection' in failures:
        assert client.tid == TID
        assert 'close_connection failed' in caplog.text
    else:
        assert client.tid is None
    if 'rollback' in failures:
        assert 'rollback failed' in caplog.text
    assert [decode_json(call.request.body) for call in responses.calls[1:]] == [
        ['begin'] + AUTH,
        ['execute'] + AUTH + [TID, 'res.users', 'fields_get'],
        ['execute'] + AUTH + [TID, 'res.users', 'write', [1], {'name': 'New name'}],
        [finish] + AUTH + [TID],
        ['close_connection'] + AUTH + [TID],
    ]


@responses.activate
def test_close_failure_after_commit_reports_the_acknowledged_commit():
    responses.add(responses.POST, URL + '/object', json=['res.users'])
    transaction_url = URL + '/ws_transaction'
    responses.add(responses.POST, transaction_url, json=TID)
    responses.add(responses.POST, transaction_url, json={'name': {'type': 'char'}})
    responses.add(responses.POST, transaction_url, json=True)
    responses.add(responses.POST, transaction_url, json=False)
    responses.add(responses.POST, transaction_url, status=210,
                  json={'exception': 'close_connection failed'})
    responses.add(responses.POST, transaction_url, json=False)

    client = MsgPackClientWst(URL, database='db', token='secret')
    with pytest.raises(MsgPackTransactionCloseError, match='acknowledged its commit') as raised:
        with client:
            client.model('res.users').write([1], {'name': 'New name'})

    assert raised.value.tid == client.tid == TID
    assert str(raised.value.close_error) == 'close_connection failed'
    client.close()
    assert client.tid is None
    assert [decode_json(call.request.body) for call in responses.calls[4:]] == [
        ['commit'] + AUTH + [TID],
        ['close_connection'] + AUTH + [TID],
        ['close_connection'] + AUTH + [TID],
    ]
