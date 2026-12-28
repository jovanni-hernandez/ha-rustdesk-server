# Security policy

This repository is public. Do not put credentials, live hostnames, or personal
network addresses in source, issues, or pull requests.

## Secret handling

Never commit credentials, RustDesk private keys, Home Assistant tokens, API
tokens, private hostnames, or personal network addresses. The RustDesk keypair
is generated at runtime and stored under the app's private persistent data
directory. Backups containing that directory must be treated as sensitive.

The repository ignores common credential, key, database, and local environment
files. The optional `scripts/check_repo_secrets.py` helper checks for
high-signal secret patterns. These checks are defense-in-depth, not proof that
a change contains no secrets: review every change before committing it.

The management panel is available through Home Assistant Ingress, accepts
requests only from the Supervisor ingress proxy, and does not receive the
Supervisor token or Home Assistant API access. It returns registered client
IDs and the public server key, never the private key.

## Reporting a vulnerability

Do not put exploit details, credentials, keys, or private infrastructure
information in a public issue. Use a private GitHub security advisory for this
repository if that feature is enabled; otherwise contact the repository owner
privately.

## Supply chain

The app downloads RustDesk Server from the official `rustdesk/rustdesk-server`
release page during image build and verifies the pinned SHA-256 digest. This
checks that the downloaded archive matches the selected digest; it does not
independently audit the upstream binaries or prove their publisher identity.
The Home Assistant base image is pinned to an explicit Alpine release tag.
