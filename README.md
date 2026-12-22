# py-gisce-client

py-gisce-client is a Python client to access the [GISCE ERP](https://github.com/gisce/erp)

## Using REST API interface

```python
from gisce import RestApiClient as Client
url = 'http://localhost:5000'
user = 'admin'
password = 'admin'
c = Client(url, user=user, password=password)
users_obj = c.model('res.users')
```

## Using MsgPack API interface
```python
from gisce import MsgPackClient as Client
url = 'http://localhost:8068'
user = 'admin'
password = 'admin'
database = 'test'
c = Client(url, database=database, user=user, password=password)
users_obj = c.model('res.users')

features = c.common.check_for_features(['my_feature'])
databases = c.db.list()
report_id = c.report('account.invoice', [1])
```

Structured ERP errors raise `gisce.MsgPackRPCError` with the original `code`
and `message`. The client reads them from the RPC response body so they remain
available when a proxy rewrites the HTTP status.

### Browsing records with context

Pass an ERP context to `browse` to affect lazy field reads, including reads
on related records. For example, to read a translated name in French:

```python
partner = c.model('res.partner').browse(1, context={'lang': 'fr_FR'})
print(partner.name)
```

Each call to `browse` takes a deep copy of the supplied context. The records
and their related records use that snapshot for lazy field reads. If you
change the context, call `browse` again to get records with a fresh cache.

### Webservice transactions with MsgPack

The ERP must expose `ws_transaction` through its MsgPack API. On deployments
where the service stores transactions in memory, route every request in a
transaction to the same ERP worker.

```python
from gisce import connect

with connect('http+msgpack-wst://localhost:8068', database='test',
             user='admin', password='admin') as client:
    users = client.model('res.users')
    users.write([1], {'name': 'New name'})
    updated = users.read([1], ['name'])
```

The context manager commits on success, rolls back if the block raises, and
attempts to close the transaction in both cases. If the block or commit raises,
the original exception propagates and any rollback or close errors are logged.
If the server acknowledges the commit and closing fails, the context manager
raises `gisce.MsgPackTransactionCloseError` with the transaction ID (`tid`) and
the underlying error (`close_error`). The writes are already committed. If the
client still has a `tid`, call `close()` to retry closing the transaction.

You can also instantiate `MsgPackClientWst` directly and call `begin()`,
`commit()` or `rollback()`, and then `close()`. Model calls use the active
transaction until it is closed. Pass `content_type='msgpack'` and install
`msgpack` to encode transaction requests in binary format.

## Using XML-RPC API interface
```python
from gisce import XmlRpcClient as Client
url = 'http://localhost:8069'
user = 'admin'
password = 'admin'
database = 'test'
c = Client(url, database=database, user=user, password=password)
users_obj = c.model('res.users')
```

### Webservice transactions with XML-RPC

```python
from gisce import XmlRpcClientWst as Client
from gisce import XmlRpcClient as Client
url = 'http://localhost:8069'
user = 'admin'
password = 'admin'
database = 'test'
c = Client(url, database=database, user=user, password=password)
c.begin() # Start a new server transaction
users_obj = c.model('res.users')
users_obj.write([1], {'name': 'Fooo'})
c.commit() # or c.rollback()
c.close()
```

A `with_statement` is supported too

```python
with Client(url, database=database, user=user, password=password) as c:
    # All of this requests will use the same transaction
    users_obj = c.model('res.users')
    users_obj.write([1], {'name': 'Fooo'})

# on exit transaction will be rollbacked / commited if errors / no errors,
# and closed
```

## Using a single method
```python
from gisce import connect
url = 'http+xmlrpc://localhost:8069'
c = connect(url,'test', user='admin', password='agmin')
users_obj = c.model('res.users')
```

Where allowed protocols are:
 - http[s]+restapi
 - http[s]+msgpack
 - http[s]+msgpack-wst (MsgPack with server transactions)
 - http[s]+xmlrpc
 - http[s]+xmlrpc-wst (XML-RPC with server transactions)

## Command-line interface

After installing the package, a `pygisceclient` command is available. This is useful for scripting and AI agent skills.

```
usage: pygisceclient [-h] --url URL --database DATABASE
                     (--token TOKEN | --user USER) [--password PASSWORD]
                     (--model MODEL | --service SERVICE) --method METHOD
                     [--service-auth {auto,raw,authenticated}]
                     [--args ARGS] [--kwargs KWARGS] [--no-verify]
```

### Options

| Option | Short | Description |
|---|---|---|
| `--url URL` | | Connection URL with protocol prefix |
| `--database DB` | `-d` | Database name |
| `--token TOKEN` | | Authentication token |
| `--user USER` | `-u` | Username |
| `--password PASS` | `-p` | Password; prompted interactively when omitted |
| `--model MODEL` | `-m` | Model name (e.g. `res.users`) |
| `--service SERVICE` | `-s` | Service name (e.g. `common`, `db`, `report`) |
| `--method METHOD` | | Method name (e.g. `search`, `check_for_features`) |
| `--service-auth MODE` | | Auth mode for service calls: `auto`, `raw`, or `authenticated` |
| `--args JSON` | | Positional arguments as a JSON array (default `[]`) |
| `--kwargs JSON` | | Keyword arguments as a JSON object (default `{}`) |
| `--no-verify` | | Disable SSL certificate verification |

### Examples

Search for active users via XML-RPC:

```bash
pygisceclient \
  --url https+xmlrpc://erp.example.com \
  --database mydb \
  --user admin \
  --password secret \
  --model res.users \
  --method search \
  --args '[[["active", "=", true]]]'
```

When `--user` is provided without `--password`, the CLI securely prompts for
the password on an interactive terminal. Non-interactive calls must provide it.

Read specific fields via REST API using a token:

```bash
pygisceclient \
  --url https+restapi://erp.example.com \
  --database mydb \
  --token myapitoken \
  --model res.users \
  --method read \
  --args '[[1, 2, 3]]' \
  --kwargs '{"fields": ["name", "login"]}'
```

The result is printed as JSON to standard output.

Call a MsgPack service directly:

```bash
pygisceclient \
  --url https+msgpack://erp.example.com \
  --database mydb \
  --token myapitoken \
  --service common \
  --method check_for_features \
  --args '[["feature_a", "feature_b"]]'
```

Service calls use positional JSON arguments. By default, `common`, `db` and
`wc` are called raw because several of their methods do not receive `database`,
`uid` and `password`; other services are called authenticated. Use
`--service-auth raw` or `--service-auth authenticated` to force one mode.

## Standalone release binary

GitHub releases include a Linux x86_64 standalone CLI binary named
`pygisceclient-linux-x86_64`, plus its `.sha256` checksum. The binary is built
with PyInstaller during the automated release workflow.

The release binary can be used without installing the Python package:

```bash
chmod +x pygisceclient-linux-x86_64
./pygisceclient-linux-x86_64 --help
```

## Automated releases

Releases are generated from conventional commits merged into `main`.
`python-semantic-release` updates `setup.py`, creates the release commit and
tag, builds the source distribution with `python setup.py sdist`, and publishes
the GitHub release assets. The version tag points to the release commit that
contains the `setup.py` version bump.

The release workflow pushes the release commit and tag from GitHub Actions. If
`main` is protected, the repository must configure `GH_PAT` with the required
permission or branch-protection bypass for this release push. Without that
bypass, the workflow will fail when pushing the version bump commit to `main`.
The GitHub release upload includes both the `dist/*` source distribution and the
`release-assets/*` standalone CLI binary plus checksum. PyPI publishing uses
`PYPI_TOKEN` when configured, falling back to the organization-level
`PYPI_MASTER_TOKEN`.

The release flow is:

1. A normal pull request is merged into `main`.
2. The release workflow runs on that merge commit.
3. `python-semantic-release` calculates the next version from conventional
   commits and existing tags.
4. The workflow updates `setup.py`, creates the release commit, and pushes that
   commit to `main`.
5. The workflow creates and pushes the version tag on that release commit.
6. The source distribution in `dist/*` and the standalone binary in
   `release-assets/*` are built from the release commit checkout.
7. The workflow creates the GitHub Release, uploads the Python distribution and
   binary assets to that release, and uploads `dist/*` to PyPI when a PyPI token
   is configured.
