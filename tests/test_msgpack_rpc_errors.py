# -*- coding: utf-8 -*-
from __future__ import absolute_import

import pytest
import responses
from requests.exceptions import HTTPError

from gisce import MsgPackClient, MsgPackClientWst, MsgPackRPCError
from gisce.compat import PY2


URL = 'http://localhost:8068'


@pytest.fixture(params=['json', 'msgpack'])
def erp_response(request):
    content_type = request.param
    if content_type == 'msgpack':
        msgpack = pytest.importorskip('msgpack')

    def reply(service, result, status=200):
        url = URL + '/' + service
        if content_type == 'json':
            responses.add(responses.POST, url, json=result, status=status)
        else:
            responses.add(
                responses.POST, url, body=msgpack.packb(result, use_bin_type=False),
                content_type='application/msgpack', status=status,
            )

    return content_type, reply


@pytest.mark.parametrize('status', [403, 502, 200])
@responses.activate
def test_wst_rpc_error_uses_original_code_and_message(status, erp_response):
    content_type, reply = erp_response
    message = u'Accés denegat'
    reply('object', ['res.users'])
    reply('ws_transaction', 'transaction-id')
    reply('ws_transaction', {'name': {'type': 'char'}})
    reply('ws_transaction', {
        'exception': 'ERP diagnostic with request ID',
        'traceback': 'ERP traceback',
        'error': {'type': 'rpc_error', 'code': 403, 'message': message},
    }, status=status)
    reply('ws_transaction', False)
    reply('ws_transaction', False)

    client = MsgPackClientWst(URL, 'db', token='test', content_type=content_type)
    with pytest.raises(MsgPackRPCError) as raised:
        with client:
            client.model('res.users').write([1], {'name': 'New name'})

    assert raised.value.code == 403
    assert raised.value.message == message
    assert str(raised.value) == (message.encode('utf-8') if PY2 else message)
    assert client.tid is None


@pytest.mark.parametrize('status', [210, 401, 503])
@responses.activate
def test_legacy_rpc_errors_still_use_the_exception_message(status, erp_response):
    content_type, reply = erp_response
    reply('object', [])
    reply('report', {'exception': 'ERP error'}, status=status)

    client = MsgPackClient(URL, 'db', token='test', content_type=content_type)
    with pytest.raises(Exception, match='^ERP error$') as raised:
        client.report('account.invoice', [1])

    assert type(raised.value) is Exception


@pytest.mark.parametrize('body_type', ['html', 'rpc-like'])
@responses.activate
def test_proxy_errors_keep_the_http_status(body_type, erp_response):
    content_type, reply = erp_response
    reply('object', [])
    if body_type == 'html':
        responses.add(
            responses.POST, URL + '/report', body='<h1>Bad Gateway</h1>',
            content_type='text/html', status=502,
        )
    else:
        reply('report', {'error': {'code': 403, 'message': 'Not an ERP fault'}}, status=502)

    client = MsgPackClient(URL, 'db', token='test', content_type=content_type)
    with pytest.raises(HTTPError) as raised:
        client.report('account.invoice', [1])

    assert raised.value.response.status_code == 502


@pytest.mark.parametrize('diagnostics', [
    {},
    {'exception': 'Application data'},
    {'traceback': 'Application data'},
    {'exception': False, 'traceback': 'Application data'},
    {'exception': 'Application data', 'traceback': False},
])
@responses.activate
def test_incomplete_rpc_error_envelope_is_returned_on_success(diagnostics, erp_response):
    content_type, reply = erp_response
    result = dict(diagnostics, error={
        'type': 'rpc_error', 'code': 403, 'message': 'Domain data',
    })
    reply('object', [])
    reply('report', result)

    client = MsgPackClient(URL, 'db', token='test', content_type=content_type)

    assert client.report('account.invoice', [1]) == result


@pytest.mark.parametrize('error', [
    {'code': 403, 'message': 'Application data'},
    {'type': 'rpc_error', 'code': 302, 'message': 'Invalid code'},
    {'type': 'rpc_error', 'code': '403', 'message': 'Invalid code type'},
    {'type': 'rpc_error', 'code': 403, 'message': {'text': 'Invalid message type'}},
])
@responses.activate
def test_only_valid_rpc_error_metadata_overrides_success(error, erp_response):
    content_type, reply = erp_response
    result = {'exception': 'ERP diagnostic', 'traceback': 'ERP traceback', 'error': error}
    reply('object', [])
    reply('report', result)

    client = MsgPackClient(URL, 'db', token='test', content_type=content_type)

    assert client.report('account.invoice', [1]) == result
