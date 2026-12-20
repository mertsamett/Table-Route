# Deployment runbook

## Current status

- Local Python and browser verification: run the checks in [TESTING.md](TESTING.md) to generate results in artifacts/.
- See [verification](TESTING.md) for the Docker checks. Running the container workflow writes `artifacts/docker-results.json` and temporarily restarts services.
- GitHub repository: https://github.com/mertsamett/Table-Route
- Public application URL: not deployed yet; Render account connection and paid-resource approval are pending.

## Render: separate persistent services

The supplied render.yaml provisions **four paid services**: one public web gateway and three private backend services. The backends each have a separate 1 GB disk. Review Render's quoted costs before creating the Blueprint.

This design uses private network service discovery and a generated shared internal credential. Only the gateway needs a public URL. Every service has its own start command and source-path build filter. The database path is /var/data inside the corresponding persistent disk.

1. Check that main contains both service contributions and render.yaml.
2. Connect that repository to the intended Render workspace.
3. Choose **New → Blueprint** and select the repository and main branch.
4. Review the four services, region, resource plans, three disks, and quoted cost.
5. Apply only after the account owner has accepted the cost.
6. Wait for every service to finish deploying. Open the public URL of table-route-group10-web.
7. Run `python tools/smoke_live.py https://ACTUAL-GATEWAY-URL`.
8. Create an administrator from the Order service shell using `python -m services.order.accounts admin --restaurant r1`. Verify checkout in a customer session and run kitchen and delivery operations in a separate administrator session.
9. Record the actual public URL here. Keep the deployment and its billing active until at least one week after the group's presentation.

If the presentation is on December 23, 2026, keep access available through at least December 30; if on December 24, through at least December 31. Account access and ongoing availability cannot be established by local tests.

The blueprint uses hostport references for service discovery. The HTTP client adds http:// when the platform supplies a host:port value. Backends are not exposed through browser CORS; the gateway serves the UI and API from one origin.

Render's free web services have ephemeral filesystems and do not support persistent disks. They can lose SQLite data when they restart or spin down. Therefore simply changing this blueprint to free plans does not preserve its data guarantees. See [Render free-instance limitations](https://render.com/docs/free) and [persistent disks](https://render.com/docs/disks).

## Existing Docker host

The same compose.yaml can run on a Docker-capable server. Its gateway binds to 127.0.0.1:8080. Place a TLS reverse proxy on that host in front of this address and point a domain at the host. Keep the three backend ports private. Keep the named volumes across updates.

Create secrets with `python tools/configure.py` on the host. Do not commit or distribute .env. Updating a single service:

```sh
docker compose up -d --build --no-deps restaurant
```

Inspect health with `docker compose ps`, the System screen, and the read-only smoke script.

## Configuration

| Variable | Meaning |
|---|---|
| SERVICE_TOKEN | Required internal credential; at least 24 characters |
| HOST | 127.0.0.1 locally; 0.0.0.0 in a container/hosting environment |
| PORT | Port of the current service |
| DATA_DIR | Writable, persistent directory for the current service only |
| RESTAURANT_URL | Restaurant HTTP origin or host:port |
| ORDER_URL | Order HTTP origin or host:port |
| DELIVERY_URL | Delivery HTTP origin or host:port |
| HTTP_TIMEOUT | Downstream timeout in seconds; default 3 |

The gateway uses a 15-second budget for proxied business calls and 1.5 seconds per health request. The browser timeout is 25 seconds. Use always-running services for the demonstration; cold-starting all dependencies is not part of this budget.

## Access model

Registration grants customer access only. The Order database owns accounts, revocable sessions and order ownership. Use HTTPS and set COOKIE_SECURE=1 on the gateway when deploying behind a TLS proxy. The gateway also enables secure cookies on Render. Each installation has its own administrators. Do not upload local credentials or data directories. Use sample addresses until real fulfilment is connected.

## References

- [Blueprint YAML reference](https://render.com/docs/blueprint-spec)
- [Web service hosting](https://render.com/docs/web-services)
- [Persistent disks](https://render.com/docs/disks)
- [Docker Compose](https://docs.docker.com/compose/)
