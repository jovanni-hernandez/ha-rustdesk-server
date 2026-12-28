# RustDesk Server for Home Assistant

A Home Assistant App that runs the official open-source RustDesk Server
`hbbs` rendezvous service and `hbbr` relay service, with an admin-only Ingress
panel for the public key, client status, and live remote-access control.

This repository owns the Home Assistant packaging and startup configuration. It
does not fork or build RustDesk Server from source. The Dockerfile downloads one
pinned official RustDesk release archive and verifies its SHA-256 digest before
installing it.

## Security boundaries

- The app requires RustDesk's server key (`-k _`); there is no insecure-mode
  option.
- The private server key and RustDesk state live in the app's private persistent
  data directory, not in this repository or the image.
- RustDesk and panel processes run as an unprivileged container user and do not
  receive the Supervisor token. The panel only returns the public key.
- The app does not request Home Assistant API access, Supervisor API access,
  host networking, host devices, or extra Linux capabilities.
- Only the RustDesk client ports are published to the host; the panel's Ingress
  listener is internal to Home Assistant.
- The control panel is available through Home Assistant Ingress, restricted to
  the Supervisor proxy, and does not add a public network port.
- The public server ports are still reachable from the Internet when forwarded
  by your router and remote access is open. The RustDesk server key identifies
  the server; it is not per-user authentication.

See [`rustdesk-server/DOCS.md`](rustdesk-server/DOCS.md) for installation,
Cloudflare DNS, network, client, and backup guidance. Read
[`SECURITY.md`](SECURITY.md) before reporting a security issue.

## Publishing from this workspace

The `hacks/push-github.sh` helper follows the GitHub authentication pattern used
by the other local projects. It uses an existing token source or OpenCode's
managed GitHub credential, passes the token to Git through a temporary askpass
script, and removes that script on exit. It never writes the token to this
repository.

## Supported host

The first version targets `amd64`, matching the Home Assistant host this app is
being prepared for. It pins RustDesk Server `1.1.16`; upgrades must update both
the version and the digest after reviewing the upstream release.

