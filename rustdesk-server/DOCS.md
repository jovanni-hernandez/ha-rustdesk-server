# RustDesk Server App

This app runs the official RustDesk Server `hbbs` rendezvous and `hbbr` relay
services. It is not RustDesk Server Pro and does not provide a browser-based
administration interface.

## Private repository access

This source repository is intended to remain private. Home Assistant Supervisor
must be able to read the repository before it can install or update the app.
Use only an access method supported by your Supervisor installation and keep
any read credential outside this repository. Do not place a token in source,
documentation, shell history, or a Git remote URL. Private-repository access
has not been tested from this development environment.

## Network setup

RustDesk uses raw TCP and UDP, not ordinary HTTP. The app declares only:

| Port | Protocol | Purpose |
| --- | --- | --- |
| 21115 | TCP | NAT-type test and online status |
| 21116 | TCP | TCP hole punching and connection service |
| 21116 | UDP | ID registration and heartbeat |
| 21117 | TCP | Relay service |

For clients outside your home, forward those exact protocols on your router to
the Home Assistant host. Do not forward ports 21114, 21118, or 21119 for this
native-client setup. Do not use a normal HTTP reverse-proxy host or Cloudflare
Tunnel for these ports.

If Cloudflare hosts your DNS, set the RustDesk A/AAAA record to **DNS only**
(grey cloud). The standard Cloudflare proxy does not proxy this TCP/UDP
protocol. DNS-only records expose your home public IP. Use a VPN instead if
you do not want that address publicly visible.

The add-on publishes ports on the Home Assistant host; router forwarding is a
separate step. Confirm your router firewall forwards only the listed ports.

## Configure RustDesk clients

After the app starts, copy the **public** key shown in its logs. Do not expose
or copy the private key. In both the controlling and target RustDesk clients,
configure:

- **ID Server**: your DNS name, such as `rustdesk.example.com`
- **Key**: the public key from the app logs
- **Relay Server**: leave blank initially; use the optional `relay` app setting
  only when clients need a different reachable relay address

The server key verifies the server identity. It is not a per-user login or
authorization mechanism; retain strong client-side authentication and
approval settings.

## Persistent state and backups

The server keypair and RustDesk state are stored in the app's private persistent
data directory. Keep that data in Home Assistant backups if you want to retain
the same server identity. Treat those backups as sensitive. If the keypair is
lost or regenerated, update the public key on every RustDesk client.

## Updates

RustDesk Server is pinned to `1.1.16` and the build fails unless the downloaded
amd64 archive matches the SHA-256 digest in the Dockerfile. Review upstream
release notes before changing the version and digest. The base image uses the
explicit Home Assistant Alpine `3.24` tag.
