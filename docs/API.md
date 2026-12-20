# HTTP API

The browser uses the gateway on port 8080. JSON request bodies require `Content-Type: application/json`. Every response has `X-Request-ID`; the same ID is propagated to downstream services.

## Gateway endpoints

| Method | Path | Behavior |
|---|---|---|
| GET | /health | Gateway liveness |
| GET | /health/ready | Aggregate service readiness |
| GET | /api/auth/me | Current user or null |
| POST | /api/auth/register | Create customer account and start a session |
| POST | /api/auth/login | Start a session with username and password |
| POST | /api/auth/logout | Revoke the session |
| POST | /api/auth/password | Update password, revoke existing sessions and start a new session |
| GET | /api/system | Restaurant owner service health and latency |
| GET | /api/platform | Platform administrator directory with restaurants, owner status, aggregate counts and 100 recent order summaries |
| PATCH | /api/admin/busy | Owner only. Set integer `minutes` from 1 to 120 or 0 to restore the base estimate |
| GET, POST | /api/admin/notifications | Owner inbox. Send the latest displayed event `id` to mark through that event as read |
| POST | /api/platform | Platform administrator listing and owner operations |
| GET | /api/restaurants | Restaurant catalogue |
| GET | /api/restaurants/{id}/menu | Restaurant and its menu |
| GET, POST | /api/profile | Private profile. Actions are favorite, address, remove and read |
| GET | /api/reviews | Public rating averages and counts by dish |
| GET | /api/reviews/{item_id} | Up to 50 recent reviews with no account identifiers |
| POST | /api/reviews | Delivered order owner only. Send order_id, item_id, rating (1–5) and optional comment (500 characters) |
| GET | /api/admin/dashboard | Administrator only. Daily totals for 30 days in Istanbul time |
| GET, POST | /api/admin/catalog | Administrator only. List, create, edit, archive or restore products |
| GET | /api/photos/{key} | Public WebP for an uploaded product photo |
| POST | /api/orders | Checkout; requires Idempotency-Key |
| GET | /api/orders | Latest 50 orders for the current account, or the managed restaurant for administrators. Customers may include the original Idempotency-Key to identify a saved checkout in this list via recovered_order. The key itself is never returned. |
| GET | /api/orders/{id} | Order with current kitchen, delivery, stage and warnings |
| POST | /api/orders/{id}/retry | Resume pending provisioning; send an empty JSON object |
| POST | /api/orders/{id}/cancel | Cancel the order before preparation starts |
| GET | /api/kitchen | Most recent 50 kitchen tickets |
| PATCH | /api/kitchen/{ticket_id} | Advance a kitchen ticket using its own `order_id` field |
| GET | /api/deliveries | Most recent 50 deliveries and available courier names |
| PATCH | /api/deliveries/{order_id} | Advance a delivery |

### Access

Menus and aggregate readiness are public. Register or sign in with JSON fields `username` and `password`. Use the returned HttpOnly session cookie on subsequent requests. Password changes accept `current` and `password`. Logout, retry and cancellation take an empty JSON object. A session expires after 12 hours.

Customers may only read, retry or cancel their own orders. Requests for other accounts’ orders return 404. Only customers can check out. Kitchen, delivery, product and reporting operations use the restaurant assigned to the administrator’s session. A manager cannot select a restaurant in the request. A 401 means authentication is required, and a 403 means access was denied.

Cancellation returns 409 if any kitchen started preparing. For a partial failure, a 202 response and CANCELLING stage allow the caller to repeat the cancellation safely.

### Platform lifecycle

Only the server-created `platform` role can access /api/platform. The existing `admin` API role is a restaurant owner. Owner operations use the restaurant ID in the verified session. The platform directory excludes credentials, customer identities, full order IDs, items, notes and delivery addresses. Order summaries contain a short reference, restaurant, timestamp, total and status.

- Send `action` set to `create` with name, cuisine, description, delivery_minutes (5–120) and optional base64 image. Use `edit` with the restaurant id to change the listing.
- Send `publish` or `archive` with id. Publication requires an active owner and available product. Archiving blocks new purchases and keeps past orders.
- Send `add_owner` with id, username and password. Use `disable` or `enable` with id and owner_id. Use `reset` with both IDs and a new password.
- When disabling the last owner, the listing must be offline and have no open deliveries or pending orders. State conflicts return 409.

### Create an order

Checkout accepts optional `kitchen_note` and `delivery_note` strings of up to 200 characters each. Each line can include an `options` array of distinct names from the current menu and an `expected_price` in minor units including extras. The service checks prices and combined quantities across variants. After a price or stock conflict, refresh the menu and review the basket before resubmitting.

```http
POST /api/orders
Content-Type: application/json
Idempotency-Key: replace-with-a-new-unique-key

{
  "customer": "Taylor",
  "address": "10 Maple Street, Building B",
  "items": [
    {"menu_item_id": "m4", "quantity": 1},
    {"menu_item_id": "m6", "quantity": 1}
  ]
}
```

A new fully provisioned order returns **201**. A completed replay returns **200**. A saved order with unfinished downstream work returns **202** and warnings. All three responses contain `order` and `warnings`.

The restaurant listing returns `base_minutes`, `busy_minutes` and the effective `delivery_minutes`. The client may pass this last value as `expected_minutes` at checkout. A stale estimate returns **409 estimate_changed**. The quote stores the accepted duration, so later changes affect new orders only.

Use the same key and payload after a network failure. Different payloads sharing a key return **409 idempotency_conflict**. Keys must contain 8–80 characters. Names must contain 2–60 trimmed characters and addresses 8–200. A basket contains 1–20 distinct menu items, each with an integer quantity of 1–20. All items must belong to a single restaurant. The optional `restaurant_id` must match that restaurant. Mixed orders return HTTP 400. Boolean quantities are rejected. Supplied price/total fields have no authority.

Amounts use integer minor units. The example totals 22500 + 7500 + 2500 = 32500 (TRY 325), including one flat fee for the whole order.

### Kitchen transitions

```json
{"status": "PREPARING"}
```

Valid sequence: ACCEPTED → PREPARING → READY. Repeating the current state is safe. Skipping or reversing a state returns 409. Unknown/malformed status values return 400.

### Delivery transitions

```json
{"status": "ASSIGNED", "courier": "Deniz"}
```

Then `{"status":"PICKED_UP"}`, then `{"status":"DELIVERED"}`. Available courier names are returned by GET /api/deliveries. Pickup before the kitchen is READY returns **409 food_not_ready**. Assignment to a different courier after assignment returns 409.

### Errors

```json
{
  "error": {
    "code": "food_not_ready",
    "message": "All kitchens must mark the order ready before pickup."
  },
  "request_id": "correlation-id"
}
```

400: invalid input. 401: missing/incorrect internal service credential. 404: missing resource. 409: conflicting request or transition. 413: payload too large. 415: incorrect content type. 503: unavailable dependency.

## Private service APIs

These endpoints require `X-Service-Token`, except GET /health. The token comes from environment configuration, never browser JavaScript. The gateway derives `X-Managed-Restaurant` from the verified session for catalogue management, ticket lists, delivery lists and status changes. It does not forward a client-supplied scope.

- Restaurant: GET /restaurants; GET /restaurants/{id}/menu; POST /quote; GET/POST /tickets; GET/PATCH /tickets/{order_id}.
- Order: GET/POST /orders; GET /orders/{id}; POST /orders/{id}/retry.
- Delivery: POST /progress (batch status lookup for up to 100 order IDs), GET/POST /deliveries; GET/PATCH /deliveries/{order_id}.

The gateway exposes only the listed routes, not an arbitrary proxy. It does not expose the private ticket-creation, delivery-creation, or quoting endpoints.

## Data flow

1. Gateway forwards checkout to Order with the idempotency key and correlation ID.
2. Order requests an authoritative Restaurant quote.
3. Order commits a PENDING snapshot in its database.
4. Order idempotently creates a single restaurant ticket and delivery.
5. Order marks the local snapshot CONFIRMED when both acknowledge.
6. A failure after step 3 leaves the persisted order PENDING. Retry repeats steps 4–5 using the original order ID.
7. Kitchen controls call Restaurant through the gateway.
8. Courier controls call Delivery through the gateway; pickup additionally calls Restaurant.
9. Tracking calls Order; Order reads Restaurant and Delivery and combines the responses.

Tracking distinguishes an unavailable state from successful progress. No message broker, distributed transaction, or hidden shared database is involved.
