# RustDesk Server App

This app runs the official RustDesk Server `hbbs` rendezvous and `hbbr` relay
services. It is not RustDesk Server Pro and does not provide user accounts,
address books, or Pro device administration. Its Home Assistant Ingress panel
shows the public server key and known client IDs and lets an administrator
open or close the RustDesk services.

## Install from the Home Assistant App Store

1. In Home Assistant, open **Settings → Apps → Install app**.
2. Open the menu and choose **Repositories**.
3. Add `https://github.com/jovanni-hernandez/ha-rustdesk-server`.
4. Find **RustDesk Server**, install it, then start it.
5. Open **RustDesk Server** from its app page to use the Ingress panel.

The source repository is public, so Supervisor does not need GitHub credentials
to fetch it. The server private key is generated at runtime in the app's
persistent data directory; it is not stored in this repository or displayed by
the panel.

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

## Control panel and remote access

Open the app's **RustDesk Server** panel in Home Assistant. The panel is served
through Ingress. Home Assistant restricts this admin-only panel to
administrators, and the app accepts requests only from the authenticated
Supervisor ingress proxy.

- **Open remote access** runs `hbbs` and `hbbr` on the configured ports.
- **Close remote access** stops both services immediately. Active sessions are
  interrupted and the ports have no RustDesk listener while closed.
- Home Assistant's port mappings remain configured while closed. The switch
  does not change the mappings or router forwarding rules.
- The open/closed choice is stored with the app data and survives an app
  restart. Existing installs default to open.

The panel copies the public key from the public-key file. It never returns the
private key. Registered client IDs come from RustDesk's local peer database;
online status is queried from `hbbs` and is unavailable while remote access is
closed. A client can take roughly 30–45 seconds to appear offline after it
disconnects because RustDesk uses a registration timeout.

The panel's **Audit and server logs** section shows persisted panel open/close
actions and recent `hbbs`/`hbbr` output. Logs are stored in the app's private
`/data/logs` directory. Each source retains at most five files of 1 MiB each,
rotating older entries out. Panel action records include the UTC time, requested
state, result, and authenticated Home Assistant user ID.

RustDesk server logs can contain client IDs and IP addresses. The panel is
admin-only, but treat app-data backups as sensitive. These are server-observed
events, not a complete session audit: direct peer-to-peer sessions may not
appear, and OSS does not provide RustDesk Pro's connection, file-transfer,
alarm, or console audit records.

## Configure RustDesk clients

After the app starts, copy the **public** key from the Ingress panel. Do not
expose or copy the private key. In both the controlling and target RustDesk
clients, configure:

- **ID Server**: your DNS name, such as `rustdesk.example.com`
- **Key**: the public key copied from the app panel
- **Relay Server**: leave blank initially; use the optional `relay` app setting
  only when clients need a different reachable relay address

The server key verifies the server identity. It is not a per-user login or
authorization mechanism; retain strong client-side authentication and
approval settings.

## Persistent state and backups

The server keypair, RustDesk state, client database, and remote-access switch
state are stored in the app's private persistent data directory. Keep that data
in Home Assistant backups if you want to retain the same server identity. Treat
those backups as sensitive. If the keypair is lost or regenerated, update the
public key on every RustDesk client.

## Updates

RustDesk Server is pinned to `1.1.16` and the build fails unless the downloaded
amd64 archive matches the SHA-256 digest in the Dockerfile. Review upstream
release notes before changing the version and digest. The base image uses the
explicit Home Assistant Alpine `3.24` tag.
