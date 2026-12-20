# Verification

Run the checks from the project root with the project's Python environment.

| Command | What it checks |
|---|---|
| python tools/run_tests.py | HTTP and process integration tests |
| python tools/browser_check.py | Desktop and mobile Chromium interactions |
| python tools/smoke_live.py URL | Reachability of the gateway and all three services |
| docker compose config -q | Compose configuration validity |
| docker compose up -d --build --wait | Container builds, startup, and health |
| python tools/docker_check.py | Real container workflow, outage recovery and persistence; creates fictional demo data |
| python tools/package_source.py | Source archive, checksums, excluded secrets, ZIP integrity |

The browser dependencies are installed with requirements-dev.txt and `python -m playwright install chromium`. On Linux CI, use `--with-deps`.

Busy-time tests verify restaurant isolation, invalid values, stale estimates and replaying the same checkout after the estimate changes. Inbox tests check that reading an owner alert does not mark customer notifications as read. Browser checks cover changing and removing extra minutes, filtering recent orders, checking the anonymous platform history and repeating a purchase without submitting a second order.

The platform tests cover role separation, draft visibility, publication prerequisites, cover photos, blocked purchases after archive, owner access revocation, reactivation and persistence. The browser suite takes a new restaurant from draft to a published menu, then archives it and checks the old link.

The integration suite checks:
- Per-restaurant menus and server-authoritative integer prices.
- Account isolation for favourites, addresses and notifications. Reviews require a delivered purchase and reject duplicate submissions.
- Product uploads, invalid extras, price changes, competing orders for the last unit, repeated cancellations, archive and restore.
- The full kitchen and courier workflow.
- Early pickup, skipped transitions, unknown couriers, malformed statuses and input validation.
- Invalid items and quantities, rejection of mixed baskets, one restaurant ticket and one delivery fee per order.
- Idempotent checkout, conflicting payloads, and six concurrent duplicate requests.
- Authentication of internal service routes and fixed gateway routing.
- Missing resources, JSON errors, response security headers and static assets.
- Request-ID propagation into all four service logs.
- Four distinct process IDs and three separately owned database schemas.
- Delivery process failure, partial success, recovery without a new order ID, and continued restaurant operation.
- Restaurant process failure before checkout without a new order.
- Persistence after restarting the Order process.

The browser checks operate the visible controls, including:
- An empty basket, keeping or replacing a basket on a restaurant change, editing quantities and persistence across reload.
- Invalid name entry, checkout, order tracking and delivery completion.
- A genuine failed early-pickup request.
- A stopped delivery process and retrying its pending order after restart.
- A 390px mobile viewport with no horizontal overflow.
- User-supplied HTML displayed as literal text.
- No uncaught JavaScript errors.

Evidence files contain execution timestamps and actual outcomes. A passing local test does not establish public hosting uptime or future CI results. Screenshots are captured from the real running UI, not mockups.

Tests run against isolated temporary databases and ports. The regular runtime and Docker databases are not reset by the integration/browser suites.
