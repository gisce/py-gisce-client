from __future__ import absolute_import
import logging

from .base import RequestsClient, PositionArgumentsModel
try:
    import msgpack
    MSGPACK_AVAILABLE = True
except ImportError:
    MSGPACK_AVAILABLE = False


logger = logging.getLogger(__name__)


class MsgPackProtocol(object):
    def __init__(self, api, endpoint, authenticated=True):
        self.api = api
        self.endpoint = endpoint
        self.authenticated = authenticated

    def __getattr__(self, item):
        def wrapper(*args, **kwargs):
            return self._call(item, *args, **kwargs)
        return wrapper

    def _call(self, method, *args, **kwargs):
        payload = [method]
        if self.authenticated:
            payload.extend([
                self.api.database,
                self.api.uid,
                self.api.password,
            ])
        payload.extend(args)
        if self.api.content_type == 'application/json':
            response = self.api.post(self.endpoint, json=payload)
            result = response.json()
        else:
            response = self.api.post(
                self.endpoint, data=msgpack.packb(payload),
                headers={'Content-Type': self.api.content_type}
            )
            result = msgpack.unpackb(response.content, raw=False)
        if response.status_code != 200:
            raise Exception(result['exception'])
        else:
            return result


class MsgPackModel(PositionArgumentsModel):
    def __init__(self, name, api):
        self.protocol = MsgPackProtocol(
            api, 'object'
        )
        super(MsgPackModel, self).__init__(name, api)

    def _call(self, method, *args, **kwargs):
        return self.protocol.execute(
            self._name,
            method,
            *args
        )


class MsgPackClient(RequestsClient):
    model_class = MsgPackModel
    raw_services = ('common', 'db', 'wc')

    def __init__(self, url, database, token=None, user=None, password=None,
                 content_type='json', verify=None):
        if user and not password and not token:
            from .compat import get_password
            password = get_password(user, password)

        super(MsgPackClient, self).__init__(url, token, user, password, verify)
        self.database = database
        assert content_type in ('json', 'msgpack')
        if content_type == 'msgpack' and not MSGPACK_AVAILABLE:
            raise Exception('msgpack is not available in this system')
        self.content_type = 'application/{}'.format(content_type)
        self.headers.pop('Authorization', None)
        self.auth = None
        self.uid = None
        self.password = None
        if token:
            self.uid = 'token'
            self.password = token
        else:
            self.login(user, password)
        self.common = self.service('common', authenticated=False)
        self.db = self.service('db', authenticated=False)
        self.report_service = self.service('report')
        self.object_service = self.service('object')
        self.models = self.object_service.obj_list()

    def login(self, user, password):
        result = self.post('common', json=['login', self.database, user, password])
        if result.status_code == 200:
            self.uid = result.json()
            self.password = password
        else:
            raise ValueError('Error with user/password')

    def service(self, name, authenticated=None):
        if authenticated is None:
            authenticated = name not in self.raw_services
        return MsgPackProtocol(self, name, authenticated=authenticated)

    def report(self, object, ids, datas=None, context=None):
        return self.report_service.report(object, ids, datas, context)

    def report_get(self, report_id):
        return self.report_service.report_get(report_id)


class MsgPackWstModel(MsgPackModel):
    def _call(self, method, *args, **kwargs):
        tid = self.api.tid
        if tid is not None:
            return self.api.sync.execute(tid, self._name, method, *args)
        return super(MsgPackWstModel, self)._call(method, *args, **kwargs)


class MsgPackTransactionCloseError(RuntimeError):
    """Closing a transaction failed after the server acknowledged its commit."""

    def __init__(self, tid, close_error):
        super(MsgPackTransactionCloseError, self).__init__(
            'Closing the transaction failed after the server acknowledged its commit'
        )
        self.tid = tid
        self.close_error = close_error


class MsgPackClientWst(MsgPackClient):
    model_class = MsgPackWstModel

    def __init__(self, url, database, token=None, user=None, password=None,
                 content_type='json', verify=None):
        super(MsgPackClientWst, self).__init__(
            url, database, token, user, password, content_type, verify
        )
        self.tid = None
        self.sync = self.service('ws_transaction')

    def __enter__(self):
        self.begin()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        tid = self.tid
        committed = False
        try:
            if exc_type is None:
                self.commit()
                committed = True
            else:
                try:
                    self.rollback()
                except Exception:
                    logger.exception('Failed to roll back webservice transaction %s', tid)
        finally:
            try:
                self.close()
            except Exception as error:
                if committed:
                    raise MsgPackTransactionCloseError(tid, error)
                logger.exception('Failed to close webservice transaction %s', tid)

    def begin(self):
        if self.tid is not None:
            raise RuntimeError('A transaction is already active')
        tid = self.sync.begin()
        if not tid:
            raise RuntimeError('The server did not return a transaction ID')
        self.tid = tid

    def _transaction_id(self):
        if self.tid is None:
            raise RuntimeError('No active transaction')
        return self.tid

    def commit(self):
        return self.sync.commit(self._transaction_id())

    def rollback(self):
        return self.sync.rollback(self._transaction_id())

    def close(self):
        try:
            if self.tid is not None:
                result = self.sync.close_connection(self.tid)
                self.tid = None
                return result
        finally:
            super(MsgPackClientWst, self).close()
