import pytest

from gisce.base import BaseClient, PositionArgumentsModel


class BrowseModel(PositionArgumentsModel):
    def _call(self, method, *args, **kwargs):
        assert method == 'read'
        self.api.calls.append((self._name, args))
        ids, fields, context, _load = args
        values = {
            'name': 'French' if (context or {}).get('lang') == 'fr_FR' else 'Default',
            'parent_id': [2, 'Parent'],
            'child_ids': [3],
        }
        return [{field: values[field] for field in fields} for _id in ids]


@pytest.fixture
def client():
    client = BaseClient()
    client.model_class = BrowseModel
    client.calls = []
    client._cache_fields['res.partner'] = {
        'name': {'type': 'char'},
        'parent_id': {'type': 'many2one', 'relation': 'res.partner'},
        'child_ids': {'type': 'one2many', 'relation': 'res.partner'},
    }
    return client


@pytest.mark.parametrize('ids', [1, [1], (1,)])
def test_browse_propagates_context_to_lazy_reads(client, ids):
    model = client.model('res.partner')
    record = model.browse(ids, context={'lang': 'fr_FR'})
    if isinstance(ids, (list, tuple)):
        record, = record

    assert not client.calls
    assert record.name == 'French'
    assert record.parent_id.name == 'French'
    assert record.child_ids[0].name == 'French'
    assert [(args[0], args[1]) for _, args in client.calls] == [
        ([1], ['name']), ([1], ['parent_id']), ([2], ['name']),
        ([1], ['child_ids']), ([3], ['name']),
    ]
    assert record.name == 'French'
    assert len(client.calls) == 5


def test_browse_without_context_preserves_default_and_isolates_cache(client):
    model = client.model('res.partner')
    assert model.browse(1).name == 'Default'
    assert model.browse(1, context={'lang': 'fr_FR'}).name == 'French'
    assert model.browse(1).name == 'Default'
    assert client.calls[-1][1][2] is None


@pytest.mark.parametrize('ids', [1, [1], (1,)])
def test_browse_snapshots_mutable_context(client, ids):
    model = client.model('res.partner')
    context = {'lang': 'fr_FR', 'allowed_company_ids': [1]}
    record = model.browse(ids, context=context)
    if isinstance(ids, (list, tuple)):
        record, = record

    assert record.name == 'French'
    parent = record.parent_id
    context['lang'] = 'en_US'
    context['allowed_company_ids'].append(2)

    assert record.name == 'French'
    assert parent.name == 'French'
    assert record.child_ids[0].name == 'French'
    assert all(args[2] == {'lang': 'fr_FR', 'allowed_company_ids': [1]}
               for _, args in client.calls)

    assert model.browse(1, context=context).name == 'Default'
    assert client.calls[-1][1][2] == {
        'lang': 'en_US', 'allowed_company_ids': [1, 2],
    }
