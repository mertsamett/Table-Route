"use strict";
const $ = (selector) => document.querySelector(selector);
const escapeHTML = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const prices = new Intl.NumberFormat("en-GB", {
  style: "currency", currency: "TRY", currencyDisplay: "narrowSymbol",
  minimumFractionDigits: 0, maximumFractionDigits: 2,
});
const money = (amount) => prices.format(amount / 100);
const label = (value) =>
  String(value || "")
    .toLowerCase()
    .replaceAll("_", " ")
    .replace(/^./, (c) => c.toUpperCase());
const shortId = (value) => String(value).slice(0, 8).toUpperCase();
const timeLabel = (value) =>
  new Date(value).toLocaleTimeString("en-GB", {
    hour: "2-digit",
    minute: "2-digit",
  });
const storage = {
  get(key, fallback) {
    try {
      return JSON.parse(localStorage.getItem(key)) ?? fallback;
    } catch {
      return fallback;
    }
  },
  set(key, value) {
    try {
      localStorage.setItem(key, JSON.stringify(value));
    } catch {
      /* The app also works without persistent browser storage. */
    }
  },
};
const accountId = document.body.dataset.account;
const isAdmin = document.body.dataset.role === "admin";
const basketKey = accountId ? "tr-basket:" + accountId : "tr-basket";
const attemptKey = "tr-checkout-attempt:" + accountId;
const state = {
  view: "discover",
  restaurants: [],
  restaurant: null,
  menu: [],
  cart: {},
  menus: new Map(),
  savedKitchens: [],
  pickupStatus: new Map(),
  orderIds: [],
  selectedOrder: null,
  tickets: [],
  deliveries: [],
  couriers: [],
  deliveryFilter: "all",
  activity: [],
  busy: false,
  changingRestaurant: false,
  refreshBusy: false,
};
let toastTimer;
let checkoutAttempt = storage.get(attemptKey, null);

function toast(message, error = false) {
  $("#toast-text").textContent = message;
  $("#toast").classList.toggle("error", error);
  $("#toast").hidden = false;
  animateChange($("#toast"), [{opacity: 0, transform: "translate(-50%,12px)"}, {opacity: 1, transform: "translate(-50%,0)"}], 220);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(
    () => ($("#toast").hidden = true),
    error ? 10000 : 5000,
  );
}
function empty(title, text, action = false) {
  return (
    '<div class="empty-state"><h2>' +
    escapeHTML(title) +
    "</h2><p>" +
    escapeHTML(text) +
    "</p>" +
    (action
      ? '<button class="button primary" data-view="discover">Browse kitchens</button>'
      : "") +
    "</div>"
  );
}
function errorPanel(error, retry) {
  return (
    '<div class="error-panel">' +
    escapeHTML(error.message) +
    '<br><button class="button secondary" data-reload="' +
    escapeHTML(retry) +
    '">Try again</button></div>'
  );
}
function statusPill(status) {
  const kind = ["PENDING", "STATUS_UNAVAILABLE", "unavailable"].includes(status)
    ? "warn"
    : status === "DELIVERED"
      ? "complete"
      : "";
  return (
    '<span class="status-pill ' +
    kind +
    '">' +
    escapeHTML(label(status)) +
    "</span>"
  );
}
async function api(path, method = "GET", payload, headers = {}) {
  const started = performance.now();
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 25000);
  let status = 0,
    requestId = "unavailable";
  try {
    const response = await fetch(path, {
      method,
      signal: controller.signal,
      headers: {
        Accept: "application/json",
        ...(payload === undefined
          ? {}
          : { "Content-Type": "application/json" }),
        ...headers,
      },
      ...(payload === undefined ? {} : { body: JSON.stringify(payload) }),
    });
    status = response.status;
    requestId = response.headers.get("X-Request-ID") || "unavailable";
    const result = await response.json().catch(() => {
      throw new Error("The service did not send a valid response. Please try again.");
    });
    if (!response.ok) {
      const error = new Error(
        result.error?.message || "The request could not be completed.",
      );
      if (status === 401 && accountId && result.error?.code === "login_required") location.reload();
      error.status = status;
      error.code = result.error?.code;
      throw error;
    }
    return result;
  } catch (error) {
    if (error.name === "AbortError")
      throw new Error(
        "The request timed out. Please try again.",
      );
    if (error instanceof TypeError)
      throw new Error(
        "Cannot reach the application. Check your connection and retry.",
      );
    throw error;
  } finally {
    clearTimeout(timer);
    state.activity.unshift({
      path,
      method,
      status,
      requestId,
      ms: Math.round(performance.now() - started),
      time: new Date().toLocaleTimeString("en-GB"),
    });
    state.activity = state.activity.slice(0, 12);
    if (state.view === "system") renderActivity();
  }
}
function renderActivity() {
  const list = $("#activity-list");
  const scrolled = list.scrollTop;
  const height = list.scrollHeight;
  list.innerHTML = state.activity.length
    ? state.activity
        .map(
          (a) =>
            '<div class="activity-row"><div class="activity-top"><span class="method ' +
            (a.method === "GET" ? "" : "write") +
            '">' +
            a.method +
            '</span><span class="activity-path" title="' +
            escapeHTML(a.path) +
            '">' +
            escapeHTML(a.path) +
            '</span><span class="activity-status ' +
            (a.status >= 400 || !a.status ? "error" : "") +
            '">' +
            (a.status || "offline") +
            '</span></div><div class="activity-meta">' +
            a.time +
            " · " +
            a.ms +
            " ms · " +
            escapeHTML(a.requestId) +
            "</div></div>",
        )
        .join("")
    : '<p class="muted">Requests will appear here as you use the application.</p>';
  if (scrolled) list.scrollTop = scrolled + list.scrollHeight - height;
}
function enterWorkspace(view, direction, oldLine) {
  const active = $(".nav-link.active");
  active.append(navLine);
  const line = navLine.getBoundingClientRect();
  if (oldLine.width && line.width) animateChange(navLine, [
    { transform: `translateX(${oldLine.left - line.left}px) scaleX(${oldLine.width / line.width})` },
    { transform: "none" },
  ], 370);

  const page = $("#view-" + view);
  const banner = page.querySelector(".page-heading, .hero");
  const edge = direction > 0 ? "0 0 0 3%" : "0 3% 0 0";
  animateChange(banner, [
    { clipPath: `inset(${edge} round 24px)`, opacity: .75, transform: `translateX(${direction * 12}px)` },
    { clipPath: "inset(0 0 0 0 round 24px)", opacity: 1, transform: "none" },
  ], 370);
  animateChange(page.querySelector(".journey"), [
    { strokeDashoffset: 1 }, { strokeDashoffset: 0 },
  ], 660, 60);
  const arrival = {
    tracking: "translateY(-14px) rotate(-9deg)",
    kitchen: "translateY(9px) scale(.94)",
    delivery: "translateX(-82px)",
    system: "scale(.92)",
  };
  animateChange(page.querySelector(".route-symbol"), [
    { transform: arrival[view], opacity: .35 },
    { transform: "none", opacity: 1 },
  ], 570, 55);
  animateChange(page.querySelector(".steam"), [
    { transform: "translateY(13px)", opacity: 0 }, { transform: "none", opacity: 1 },
  ], 480, 175);
  page.querySelectorAll(".servers rect").forEach((node, i) => {
    animateChange(node, [{opacity: .12}, {opacity: 1}], 210, 165 + i * 80);
  });
  animateChange(page.querySelector(".work-content, .restaurant-grid"), [
    { transform: `translateX(${direction * 14}px)`, opacity: .35 },
    { transform: "none", opacity: 1 },
  ], 350, 45);
}
const navLine = document.createElement("span");
navLine.className = "nav-line";
$(".nav-link.active").append(navLine);
async function setView(view, scroll = true, push = true) {
  if (!["discover", "tracking", "kitchen", "delivery", "system"].includes(view))
    view = "discover";
  if (isAdmin && view === "discover") view = "tracking";
  if (!isAdmin && !["discover", "tracking"].includes(view)) {
    history.replaceState(null, "", "#discover");
    view = "discover";
  }
  if (view === "tracking" && !accountId) {
    history.replaceState(null, "", "#discover");
    showAccount("login", "tracking");
    return;
  }
  if (view === "discover" && push) marketHome(false);
  const previousView = state.view;
  const oldLine = navLine.getBoundingClientRect();
  state.view = view;
  document
    .querySelectorAll(".view")
    .forEach((el) => (el.hidden = el.id !== "view-" + view));
  document.querySelectorAll(".nav-link").forEach((el) => {
    el.classList.toggle("active", el.dataset.view === view);
    if (el.dataset.view === view) el.setAttribute("aria-current", "page");
    else el.removeAttribute("aria-current");
  });
  document.title = viewTitles[view] + " | Table & Route";
  if (view === "discover" && !hero.dataset.visited) {
    hero.dataset.visited = "true";
    animateChange($("#hero-photo"), [{transform: "scale(1.045)"}, {transform: "none"}], 760);
    traceRoute();
  }
  if (previousView !== view) {
    cancelFlight();
    const views = Object.keys(viewTitles);
    enterWorkspace(view, views.indexOf(view) > views.indexOf(previousView) ? 1 : -1, oldLine);
  }
  if (push && location.hash !== "#" + view) history.pushState(null, "", "#" + view);
  showBasketShortcut();
  if (scroll) {
    $("#main").focus({preventScroll: true});
    window.scrollTo({ top: 0, behavior: "instant" });
  }
  if (view === "system") renderActivity();
  if (view === "tracking") await loadTracking();
  if (view === "kitchen") await loadKitchen();
  if (view === "delivery") await loadDeliveries();
  if (view === "system") await loadHealth();
}
const menuImages = {
  m1: "margherita", m2: "mushroom", m3: "lemon", m4: "bowl", m5: "garden",
  m6: "berry", m7: "burger", m8: "fries", m9: "shake",
};
const features = {
  r1: {
    photo: "oven", line: "Good food.", word: "closer.",
    description: "Explore local restaurants, from a slice of pizza to a freshly brewed coffee.",
  },
  r2: {
    photo: "greens", line: "Fresh bowls.", word: "greener.",
    description: "Pick roasted vegetables with tahini or crisp greens with avocado and toasted seeds.",
  },
  r3: {
    photo: "grill", line: "Big bites.", word: "bolder.",
    description: "Pair a cheddar burger with golden fries and a vanilla shake from Bun Theory.",
  },
  r4: {photo:"adana",line:"Live fire.",word:"smokier.",description:"Follow the charcoal to Köz Ocakbaşı for hand-minced kebab and grilled meats."},
  r5: {photo:"doner",line:"Warm wraps.",word:"spicier.",description:"Find tender beef and chicken döner wrapped to order at Döner Sokak."},
  r6: {photo:"wings",line:"Sticky wings.",word:"crispier.",description:"Pick your favourite from crunchy buttermilk chicken to glazed wings."},
  r7: {photo:"cappuccino",line:"Slow starts.",word:"sweeter.",description:"Pair a double espresso with a warm croissant or a slice of raspberry cake."},
  r8: {photo:"maki",line:"Fresh rolls.",word:"brighter.",description:"Explore Nori House for hand-rolled sushi, nigiri and hot ramen."},
};
const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
function animateChange(element, frames, duration, delay = 0, easing = "cubic-bezier(.2,.8,.2,1)") {
  if (!element?.animate || reducedMotion.matches || document.hidden) return;
  element.getAnimations().forEach((animation) => {
    if (animation.id === "feedback") animation.cancel();
  });
  return element.animate(frames, {
    id: "feedback", duration, delay, fill: delay ? "backwards" : "none",
    easing,
  });
}
const deliveryTime = (r) => r.delivery_minutes + "–" + (r.delivery_minutes + 10);
const icons = {
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  check: '<path d="m5 12 4 4L19 6"/>',
  arrow: '<path d="M4 12h16m-7-7 7 7-7 7"/>',
  plus: '<path d="M5 12h14M12 5v14"/>',
  minus: '<path d="M5 12h14"/>',
  bag: '<path d="M5 7h14l1.4 13H3.6L5 7Zm4 2V6a3 3 0 0 1 6 0v3"/>',
  pin: '<path d="M20 10c0 6-8 12-8 12S4 16 4 10a8 8 0 1 1 16 0Z"/><circle cx="12" cy="10" r="2.5"/>',
  receipt: '<path d="M5 3h14v18l-3-2-4 2-4-2-3 2zM9 8h6m-6 5h4"/>',
  kitchen: '<path d="M2 17h20m-18 0a8 8 0 1 1 16 0M12 9V6m-2 0h4M5 20h14"/>',
  bike: '<circle cx="5" cy="17" r="3.5"/><circle cx="19" cy="17" r="3.5"/><path d="M5 17l4-8 5 8H5m9 0 3-9m2 9-3-13h-3M7 9h4"/>',
  courier: '<circle cx="12" cy="8" r="4"/><path d="M4 21a8 8 0 0 1 16 0"/>',
};
const icon = (name) => `<svg viewBox="0 0 24 24" aria-hidden="true">${icons[name]}</svg>`;
const viewTitles = {
  discover: "Discover", tracking: isAdmin ? "Order management" : "My orders", kitchen: "Kitchen",
  delivery: "Delivery", system: "System",
};
function goTo(target) {
  target.focus({ preventScroll: true });
  target.scrollIntoView({ block: "start" });
}
const hero = $(".hero");
function traceRoute() {
  animateChange($(".route-line path"), [{strokeDashoffset: 1}, {strokeDashoffset: 0}], 510, 100);
  animateChange($(".route-line circle"), [{opacity: 0}, {opacity: 1}], 120, 500);
}
let feature = 0;
let requestedFeature = 0;
let pendingPicture;
async function showFeature(delta = 0) {
  const kitchens = state.restaurants;
  $(".featured").hidden = kitchens.length < 2;
  $(".time-seal").hidden = !kitchens.length;
  if (!kitchens.length) return;
  requestedFeature = (requestedFeature + delta + kitchens.length) % kitchens.length;
  const current = kitchens[requestedFeature];
  const slide = features[current.id] || {line:"Local food.",word:"closer.",description:current.description};
  const source = current.cover || (slide.photo ? "/assets/images/"+slide.photo+".webp" : restaurantPhoto(current.id));
  const mobile = !current.cover && ["r1","r2","r3"].includes(current.id) ?
    "/assets/images/"+slide.photo+"-small.webp" : source;
  // Decode the correct mobile or desktop crop before revealing it. Only the
  // latest request can become visible, even when several swipes overlap.
  pendingPicture?.remove();
  pendingPicture = null;
  hero.removeAttribute("aria-busy");
  if ($("#hero-photo").getAttribute("src") !== source) {
    const previous = hero.querySelector("picture:not(.outgoing)");
    const next = document.createElement("picture");
    next.hidden = true;
    next.innerHTML = `<source media="(max-width: 720px)" srcset="${esc(mobile)}">
      <img src="${esc(source)}" width="1440" height="760" alt="">`;
    pendingPicture = next;
    previous.after(next);
    hero.setAttribute("aria-busy", "true");
    try {
      await next.querySelector("img").decode();
    } catch {
      if (pendingPicture !== next) return;
      next.remove();
      pendingPicture = null;
      requestedFeature = feature;
      hero.removeAttribute("aria-busy");
      toast("Couldn’t load this photo. Choose a kitchen below or try again.", true);
      return;
    }
    if (pendingPicture !== next) return;
    pendingPicture = null;
    hero.removeAttribute("aria-busy");
    hero.querySelector(".outgoing")?.remove();
    previous.classList.add("outgoing");
    previous.querySelector("img").removeAttribute("id");
    next.querySelector("img").id = "hero-photo";
    next.hidden = false;
    const origin = delta > 0 ? "87% 62%" : "13% 62%";
    const reveal = animateChange(next, [
      { clipPath: "circle(0% at " + origin + ")" },
      { clipPath: "circle(120% at " + origin + ")" },
    ], 560, 0, "cubic-bezier(.38,.12,.32,1)");
    if (reveal) reveal.finished.then(() => previous.remove(), () => previous.remove());
    else previous.remove();
    animateChange(next.querySelector("img"), [{ transform: "scale(1.075)" }, { transform: "none" }], 680);
    animateChange($(".hero-copy h1"), [{transform: "translateX(" + delta * 9 + "px)"}, {transform: "none"}], 310);
    animateChange($(".time-seal"), [{transform: "rotate(-4deg) scale(.93)"}, {transform: "rotate(11deg)"}], 390);
    traceRoute();
  }
  feature = requestedFeature;
  hero.dataset.kitchen = current.id;
  $("#hero-line").textContent = slide.line;
  $("#hero-word").textContent = slide.word;
  $("#hero-description").textContent = slide.description;
  $(".seal-value").textContent = deliveryTime(current);
  $("#featured-menu").innerHTML = escapeHTML(current.name) + icon("arrow");
  $("#featured-menu").setAttribute("aria-label",
    `Open menu for ${current.name}, ${deliveryTime(current)} minutes, ${feature + 1} of ${kitchens.length}`);
  $(".feature-progress").innerHTML = kitchens.map((_, i) =>
    `<span class="${i === feature ? "active" : ""}"></span>`).join("");
}
function renderRestaurants() {
  const sort = $("#sort").value;
  const kitchens = [...state.restaurants];
  if (sort === "name") kitchens.sort((a, b) => a.name.localeCompare(b.name));
  if (sort === "delivery_minutes") kitchens.sort((a, b) => a.delivery_minutes - b.delivery_minutes);
  $("#restaurants").innerHTML = kitchens.map((r) => {
    const selected = basketGroups().some(g=>g.id===r.id);
    return `<div class="kitchen-tile"><button class="restaurant-card" data-restaurant="${escapeHTML(r.id)}" aria-pressed="${selected}">
      <span class="restaurant-image">
        <img src="${esc(restaurantPhoto(r.id))}" width="600" height="340" alt="" loading="lazy">
        <span class="duration${r.busy_minutes ? " busy-duration" : ""}">${icon("clock")}${r.busy_minutes ? "Busy · " : ""}${deliveryTime(r)} min</span>
      </span>
      <span class="restaurant-detail">
        <span><strong>${escapeHTML(r.name)}</strong>
        <span class="restaurant-meta">${escapeHTML(r.cuisine)}<span data-kitchen-count="${escapeHTML(r.id)}" hidden></span></span></span>
        <span class="restaurant-action">${icon(selected ? "check" : "arrow")}</span>
      </span>
    </button>${favoriteButton(r)}</div>`;
  }).join("");
}
async function openMenu(id, push=true) {
  if (isAdmin || state.busy || state.changingRestaurant || !state.restaurants.some(r=>r.id===id)) return;
  if (!(await selectRestaurant(id))) return;
  clearFilters();
  query.value="";
  showMarket("menu");
  refreshDishes();
  if (push && location.hash!=="#menu-"+id) history.pushState(null,"","#menu-"+id);
  if (state.view==="discover") {
    $("#back-market").focus({preventScroll:true});
    window.scrollTo({top:0,behavior:"instant"});
  }
}
async function selectRestaurant(id, refreshAll = false) {
  if (state.changingRestaurant || state.busy) return;
  state.changingRestaurant = true;
  $("#menu-items").setAttribute("aria-busy", "true");
  $("#menu-items").innerHTML = '<p class="loading-panel" role="status">Loading menu…</p>';
  $("#checkout-button").disabled = true;
  try {
    // Restore all kitchens in a saved basket before validating any of its items.
    const restoring = !state.restaurant && Object.keys(state.cart).length;
    const ids = state.restaurants.filter(r => refreshAll || r.id === id ||
      (restoring && state.savedKitchens.includes(r.id))).map(r => r.id);
    const menus = await Promise.all(ids.map(rid =>
      api("/api/restaurants/" + encodeURIComponent(rid) + "/menu")));
    for (const result of menus) state.menus.set(result.restaurant.id, result.items);
    for (const {restaurant} of menus) Object.assign(state.restaurants.find(r=>r.id===restaurant.id), restaurant);
    state.restaurant = menus.find(result => result.restaurant.id === id).restaurant;
    state.menu = state.menus.get(id);
    const available = new Set([...state.menus.values()].flat().filter(m => m.available).map(m => m.id));
    const saved = Object.entries(state.cart);
    state.cart = Object.fromEntries(saved.filter(([key, n]) =>
      available.has(key.split("~")[0]) && variant(key) && Number.isInteger(n) && n >= 1 && n <= 20));
    if (saved.length !== Object.keys(state.cart).length && !refreshAll)
      toast(checkoutAttempt ? "Your basket changed. Check My orders for your last checkout." :
        "Unavailable items were removed from your basket.", true);
    if (restoring) restoreCheckout();
    renderRestaurants();
    if (marketMode!=="home") renderMenu();
    return true;
  } catch (error) {
    if (state.restaurant) renderMenu();
    else $("#menu-items").innerHTML = errorPanel(error, "discover");
    toast(error.message, true);
    return false;
  } finally {
    state.changingRestaurant = false;
    $("#menu-items").removeAttribute("aria-busy");
    renderCart();
  }
}
async function loadRestaurants() {
  $("#sort").disabled = true;
  $("#restaurants").innerHTML = '<p class="loading-panel" role="status">Finding kitchens…</p>';
  try {
    const { restaurants } = await api("/api/restaurants");
    state.restaurants = restaurants;
    for (const rid of state.menus.keys())
      if (!restaurants.some(r=>r.id===rid)) state.menus.delete(rid);
    if (isAdmin) {
      const name=restaurants[0]?.name || "Restaurant";
      $("#rate-label").textContent=name+(restaurants[0]?.status==="draft"?" · Draft":restaurants[0]?.status==="archived"?" · Archived":"");
      $("#view-tracking h1").textContent=name;
      $("#restaurant-label").textContent=name;
      paintBusy(restaurants[0]);
      return;
    }
    showFeature();
    drawCategories();
    if (!restaurants.length) {
      hero.hidden = $("#kitchens").hidden = true;
      $("#restaurants").innerHTML = empty("No kitchens available", "Check back later for new menus.");
      return;
    }
    const basket = storage.get(basketKey, {});
    if (!state.restaurant && basket?.cart && typeof basket.cart === "object")
      state.cart = basket.cart;
    let requested=location.hash.match(/^#menu-(r[1-9][0-9]*)$/)?.[1];
    if (requested && !restaurants.some(r=>r.id===requested)) {
      requested=null;
      history.replaceState(null,"","#discover");
      marketHome(false);
      toast("This restaurant is no longer taking orders. Choose another restaurant.",true);
    }
    const preferred = requested || state.restaurant?.id || basket?.restaurantId;
    state.savedKitchens = Array.isArray(basket?.kitchens) ? basket.kitchens : [preferred];
    $("#rate-label").textContent = money(restaurants[0].delivery_fee) + " flat delivery";
    const id = restaurants.find((r) => r.id === preferred)?.id || restaurants[0].id;
    renderRestaurants();
    const loaded = await selectRestaurant(id);
    if (!loaded) {
      $("#restaurants").innerHTML=errorPanel(new Error("Menu unavailable. Please try again."),"discover");
    } else if (basketGroups().length>1 && !modal.open) chooseSavedBasket(basketGroups());
    else if (location.hash === "#basket") await visitBasket();
    else if (requested || (checkoutAttempt && state.view==="discover")) {
      showMarket("menu");
      refreshDishes();
    } else if (marketMode==="results") await searchDishes();
    else if (query.value.trim()) await marketSearch();
    $("#sort").disabled = false;
  } catch (error) {
    $("#restaurants").innerHTML = errorPanel(error, "discover");
  }
}
function renderMenu() {
  menuResults();
}
function cartLine(item) {
  const name = escapeHTML(item.name);
  const amount = state.cart[item.id];
  return `<div class="cart-line"><div>
    <div class="cart-line-name">${name}</div>${optionLabel(item)}
    <div class="cart-line-price">${money(item.price * amount)}</div>
    </div><div class="quantity">
      <button type="button" data-quantity="${item.id}" data-delta="-1" aria-label="Remove one ${name}">${icon("minus")}</button>
      <span>${amount}</span>
      <button type="button" data-quantity="${item.id}" data-delta="1" aria-label="Add one ${name}">${icon("plus")}</button>
    </div></div>`;
}
function basketGroups() {
  return state.restaurants.flatMap(({id, name}) => {
    const items = Object.keys(state.cart).map(variant).filter(item => item?.restaurant_id === id);
    const count = items.reduce((sum, item) => sum + state.cart[item.id], 0);
    return count ? [{id, name, items, count, shop:state.restaurants.find(r=>r.id===id)}] : [];
  });
}
function renderCart() {
  const groups = basketGroups();
  const items = groups.flatMap(group => group.items);
  $("#more-kitchens").hidden = !groups.length;
  $("#more-kitchens").disabled = state.busy;
  for (const badge of document.querySelectorAll("[data-kitchen-count]")) {
    const total = groups.find(g => g.id === badge.dataset.kitchenCount)?.count;
    badge.hidden = !total;
    badge.textContent = total ? total + " in basket" : "";
  }
  const count = items.reduce((sum, item) => sum + state.cart[item.id], 0);
  $("#cart-count").textContent = $("#header-count").textContent = count;
  $("#mobile-basket-count").textContent = count;
  for (const badge of document.querySelectorAll("[data-count]")) {
    const amount = totalUnits(badge.dataset.count);
    badge.hidden = amount === 0;
    badge.textContent = amount + " in basket";
  }
  $("#customer").disabled = $("#address").disabled = !count || state.busy;
  if (!count) {
    for (const field of [$("#customer"), $("#address")]) {
      field.removeAttribute("aria-invalid");
      $("#" + field.id + "-error").hidden = true;
    }
  }
  showBasketShortcut();
  $("#cart-items").innerHTML = groups.length
    ? (groups.length>1 ? '<button id="resolve-cart" class="text-action" type="button">Choose one restaurant to continue</button>' : "") + groups.map(group => `<section class="cart-group">
        <h3>${escapeHTML(group.name)}<span>${group.count} ${group.count === 1 ? "item" : "items"}</span></h3>
        <p class="basket-estimate" data-estimate="${group.id}">${estimateText(group.shop)}</p>
        ${group.items.map(cartLine).join("")}</section>`).join("")
    : '<div class="empty-cart">' + icon("bag") + '<strong>Your basket is empty</strong>Add a dish from the menu to get started.</div>';
  const subtotal = items.reduce(
    (sum, item) => sum + item.price * state.cart[item.id],
    0,
  );
  const fee = items.length ? state.restaurants[0].delivery_fee : 0;
  $("#mobile-basket-total").textContent = money(subtotal + fee);
  $("#cart-totals").innerHTML = items.length
    ? '<div class="totals"><div><span>Subtotal</span><span>' +
      money(subtotal) +
      "</span></div><div><span>Flat delivery fee</span><span>" +
      money(fee) +
      '</span></div><div class="total"><span>Total</span><span>' +
      money(subtotal + fee) +
      "</span></div></div>"
    : "";
  $("#checkout-button").disabled = !items.length || state.busy || groups.length!==1;
  if ($("#resolve-cart")) $("#resolve-cart").onclick=()=>chooseSavedBasket(groups);
  for (const button of document.querySelectorAll("[data-quantity], [data-add], [data-restaurant], #featured-menu")) {
    const item = button.dataset.add && dishById(button.dataset.add);
    button.disabled = state.busy || (item && !item.available) ||
      (button.dataset.delta === "1" && state.cart[button.dataset.quantity] >= 20);
  }
  if (state.restaurant)
    storage.set(basketKey, {
      restaurantId: state.restaurant.id,
      kitchens: groups.map(group => group.id),
      cart: state.cart,
    });
}
// Only fly to a visible destination. The in-menu count remains available
// when both basket controls are off screen or motion is reduced.
let flight;
function cancelFlight() {
  flight?.effect.target.remove();
  flight?.cancel();
  flight = null;
}
window.addEventListener("scroll", cancelFlight, { passive: true });
window.addEventListener("resize", cancelFlight);
reducedMotion.addEventListener("change", () => {
  if (reducedMotion.matches) {
    cancelFlight();
    for (const animation of document.getAnimations()) {
      if (animation.id === "feedback") animation.cancel();
    }
  }
});
function basketFeedback(id, addedFromMenu) {
  cancelFlight();
  if (reducedMotion.matches || !document.body.animate || document.hidden) return;
  const badge = $(`[data-count="${id}"]`);
  const pop = [{transform: "scale(.86)"}, {transform: "scale(1.12)"}, {transform: "none"}];
  if (badge) animateChange(badge, pop, 230);
  const target = [$("#cart-count"), $("#mobile-basket-count"), $("#header-count")].find(el => {
    const rect = el.getBoundingClientRect();
    return rect.width && rect.top >= 0 && rect.bottom <= innerHeight;
  });
  if (!target) return;
  if (!badge || !addedFromMenu) return animateChange(target, pop, 240);
  const card = badge.closest(".food-card");
  const from = card.querySelector(".add-button").getBoundingClientRect();
  const to = target.getBoundingClientRect();
  if (from.top < 0 || from.bottom > innerHeight) {
    animateChange(target, pop, 240);
    return;
  }
  const token = card.querySelector("img").cloneNode();
  token.className = "basket-flight";
  token.loading = "eager";
  document.body.append(token);
  const x = from.left + from.width / 2 - 20, y = from.top + from.height / 2 - 20;
  const dx = to.left + to.width / 2 - 20, dy = to.top + to.height / 2 - 20;
  flight = token.animate([
    {transform: `translate(${x}px,${y}px) scale(.55)`, opacity: 0},
    {transform: `translate(${(x + dx) / 2}px,${Math.max(0, (y + dy) / 2 - 64)}px)`, opacity: 1, offset: .42},
    {transform: `translate(${dx}px,${dy}px) scale(.35)`, opacity: .5},
  ], {duration: 430, fill: "forwards", easing: "cubic-bezier(.3,.1,.45,1)"});
  flight.oncancel = () => token.remove();
  flight.onfinish = () => {
    token.remove();
    flight = null;
    animateChange(target, pop, 230);
  };
}
function changeQuantity(id, delta, addedFromMenu = false) {
  const item = variant(id);
  if (state.busy || state.changingRestaurant || !item || (!item.available && delta > 0)) return;
  const previous = basketGroups();
  if (delta > 0 && previous.some(group=>group.id!==item.restaurant_id)) {
    switchBasket(item,previous);
    return "switch";
  }
  const quantity = totalUnits(item.menu_item_id) + delta;
  if (delta > 0 && item.stock !== null && quantity > item.stock) {
    toast("Only " + item.stock + " available.", true);
    return;
  }
  const next = (state.cart[id] || 0) + delta;
  if (delta > 0 && (quantity > 20 || (!state.cart[id] && Object.keys(state.cart).length >= 20))) {
    toast("You can add up to 20 of each item.", true);
    return;
  }
  if (next <= 0) delete state.cart[id];
  else state.cart[id] = next;
  const focused = document.activeElement.dataset;
  $("#checkout-error").hidden = true;
  renderCart();
  if (focused.quantity) {
    const target = document.querySelector(`[data-quantity="${id}"][data-delta="${delta}"]:enabled`) ||
      document.querySelector(`[data-quantity="${id}"]`) || $("#basket");
    target.focus({preventScroll: true});
  }
  $("#basket-announcement").textContent = item.name + " in basket: " + (state.cart[id] || 0);
  basketFeedback(item.menu_item_id, addedFromMenu);
  return true;
}
function showBasketShortcut() {
  $("#mobile-basket").hidden = !state.restaurant || state.view !== "discover" || state.basketVisible ||
    !Object.keys(state.cart).length || state.busy;
}
new IntersectionObserver(([entry]) => {
  state.basketVisible = entry.isIntersecting;
  showBasketShortcut();
}).observe($("#basket"));

function validateField(field) {
  const length = Array.from(field.value.trim()).length;
  const valid = length >= field.minLength && length <= field.maxLength;
  const error = $("#" + field.id + "-error");
  field.setAttribute("aria-invalid", String(!valid));
  error.hidden = valid;
  error.textContent = valid ? "" : field.id === "customer"
    ? "Enter a name with 2 to 60 characters."
    : "Enter an address with 8 to 200 characters.";
  return valid;
}
$("#checkout-form").addEventListener("input", ({target}) => {
  if (target.hasAttribute("aria-invalid")) validateField(target);
  $("#checkout-error").hidden = true;
});
function checkoutPayload() {
  const groups = basketGroups();
  return {
    restaurant_id: groups[0]?.id,
    expected_minutes: groups[0]?.shop.delivery_minutes,
    customer: $("#customer").value.trim(),
    address: $("#address").value.trim(),
    kitchen_note: $("#kitchen-note").value.trim(),
    delivery_note: $("#delivery-note").value.trim(),
    items: Object.entries(state.cart)
      .sort(([a], [b]) => a.localeCompare(b))
      .map(purchaseLine),
  };
}
// Use the original request, if a response was lost.
function restoreCheckout() {
  if (!checkoutAttempt) return;
  try {
    const previous = JSON.parse(checkoutAttempt.signature);
    const current = checkoutPayload();
    if (previous.restaurant_id !== current.restaurant_id ||
        JSON.stringify(previous.items) !== JSON.stringify(current.items)) return;
    $("#customer").value = previous.customer;
    $("#address").value = previous.address;
    $("#kitchen-note").value = previous.kitchen_note || "";
    $("#delivery-note").value = previous.delivery_note || "";
    $("#checkout-error").textContent =
      "Order not confirmed. Retry with these details to check the same order.";
    $("#checkout-error").hidden = false;
  } catch {
    checkoutAttempt = null;
  }
}
async function checkout(event) {
  event.preventDefault();
  if (state.busy || state.changingRestaurant || !state.restaurant || !Object.keys(state.cart).length)
    return;
  if (basketGroups().length!==1) return chooseSavedBasket(basketGroups());
  if (!accountId) return showAccount("login", "basket");
  const payload = checkoutPayload();
  const invalid = [$("#customer"), $("#address")].filter((field) => !validateField(field));
  if (invalid.length) {
    invalid[0].focus();
    return;
  }
  $("#checkout-error").hidden = true;
  // A changing estimate must not turn a lost response into a second purchase.
  if (checkoutAttempt?.signature) {
    const previous = JSON.parse(checkoutAttempt.signature);
    const withoutTime = data => JSON.stringify({...data, expected_minutes:undefined});
    if (withoutTime(previous) === withoutTime(payload)) payload.expected_minutes = previous.expected_minutes;
  }
  const signature = JSON.stringify(payload);
  if (!checkoutAttempt?.key || checkoutAttempt.signature !== signature) {
    checkoutAttempt = { signature, key: crypto.randomUUID(), cart: JSON.stringify(state.cart) };
    storage.set(attemptKey, checkoutAttempt);
  }
  state.busy = true;
  renderCart();
  $("#checkout-button").setAttribute("aria-busy", "true");
  $("#checkout-button").textContent = "Placing your order…";
  try {
    const result = await api("/api/orders", "POST", payload, {
      "Idempotency-Key": checkoutAttempt.key,
    });
    updateProfile().catch(()=>{});
    if (isAdmin) switchDesk("orders");
    const id = result.order.id;
    state.orderIds = [id, ...state.orderIds.filter((x) => x !== id)].slice(
      0,
      50,
    );
    resetOrderFilters();
    state.selectedOrder = id;
    rememberOrder(result.order);
    state.cart = {};
    $("#checkout-form").reset();
    checkoutAttempt = null;
    storage.set(attemptKey, null);
    renderCart();
    updateOrderCount();
    if (state.view === "discover" || state.view === "tracking") {
      await setView("tracking");
      revealOrder();
    }
    toast(
      result.warnings.length
        ? "Your order is saved. Retry confirmation to continue."
        : "Order placed. Follow its progress here.",
      result.warnings.length > 0,
    );
  } catch (error) {
    if (["estimate_changed", "stock_changed", "item_unavailable", "price_changed", "invalid_options"].includes(error.code)) {
      checkoutAttempt = null;
      storage.set(attemptKey, null);
      state.busy = false;
      if (error.code==="estimate_changed") await syncEstimates();
      else if (!await selectRestaurant(state.restaurant.id, true) && error.code==="item_unavailable") {
        marketHome(false);
        history.replaceState(null,"","#discover");
        await loadRestaurants();
        toast(error.message,true);
      }
    }
    const emptied = !Object.keys(state.cart).length &&
      ["stock_changed", "item_unavailable", "invalid_options"].includes(error.code);
    $("#checkout-error").textContent = emptied
      ? "Your selection is no longer available. No order was placed. Choose another dish."
      : error.message +
      (error.status < 500 ? "" : " Retry with the same details to avoid a duplicate order.");
    $("#checkout-error").hidden = false;
  } finally {
    state.busy = false;
    $("#checkout-button").removeAttribute("aria-busy");
    $("#checkout-button").textContent = "Place order";
    renderCart();
  }
}
function updateOrderCount() {
  $("#order-count").textContent = state.orderIds.length;
  $("#order-count").hidden = !state.orderIds.length;
}
const orderPreviews = new Map();
function restaurantPhoto(id, fallback) {
  const cover = { r1: "margherita", r2: "bowl", r3: "burger", r4:"adana", r5:"doner", r6:"wings", r7:"cappuccino", r8:"salmon" }[id];
  const shop=state.restaurants.find(r=>r.id===id);
  return shop?.cover || (cover && "/assets/images/"+cover+".webp") || shop?.sample || fallback || "/assets/mark.svg";
}
function rememberOrder(order) {
  const preview = { photo: order.quote.items[0]?.photo, kitchen: order.quote.restaurant_ids?.[0] || order.quote.restaurant_id,
    name: order.quote.restaurant_name, total: order.quote.total, date: order.created_at };
  orderPreviews.set(order.id, preview);
  preview.group = order.status === "CANCELLED" ? "cancelled" :
    (order.progress === "DELIVERED" || order.stage === "DELIVERED") ? "delivered" :
    order.progress === "UNKNOWN" ? "unknown" : "active";
  preview.dishes = order.quote.items.map(i=>i.name).join(" ");
  if (isAdmin) preview.customer = order.customer;
}
const shortDate = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short" });
function renderOrderList() {
  $(".order-list-panel").hidden = !state.orderIds.length;
  const query = $("#order-search")?.value.trim().toLowerCase().replace(/^#/, "");
  const filter = $(".order-filters [aria-pressed=true]").dataset.history;
  const matching = state.orderIds.filter(id => {
    const saved = orderPreviews.get(id);
    return (filter==="all" || filter===saved?.group) &&
      [id, saved?.customer, saved?.name,saved?.dishes].some(value => value?.toLowerCase().includes(query));
  });
  const html = matching.map((id) => {
    const selected = id === state.selectedOrder;
    const saved = orderPreviews.get(id);
    const known = saved && saved.kitchen &&
      Number.isFinite(saved.total) && Number.isFinite(Date.parse(saved.date));
    const preview = known ? `<img width="50" height="50" loading="lazy" alt=""
      src="${esc(restaurantPhoto(saved.kitchen,saved.photo))}">
      <span>${isAdmin ? `<small>${escapeHTML(saved.customer)}</small>` : ""}<strong>${escapeHTML(saved.name || restaurantName(saved.kitchen))}</strong>
        <span class="history-status ${saved.group}">${label(saved.group)}</span><small>${shortDate.format(new Date(saved.date))} · ${money(saved.total)} · #${shortId(id)}</small></span>`
      : icon("receipt") + `<span><strong>Order #${shortId(id)}</strong><small>View details</small></span>`;
    return `<button class="order-select${selected ? " selected" : ""}" aria-pressed="${selected}" data-order="${id}">${preview}</button>`;
  }).join("");
  const focused = document.activeElement.dataset.order;
  setHTMLIfChanged("#order-list", html || '<p class="muted small">No matching orders.</p>');
  if (focused) $('[data-order="' + focused + '"]')?.focus({ preventScroll: true });
}
$("#order-search")?.addEventListener("input", renderOrderList);
async function syncOrders(version) {
  const key = state.view === "tracking" && checkoutAttempt?.key;
  const {orders, recovered_order} = await api("/api/orders", "GET", undefined,
    key ? {"Idempotency-Key":key} : {});
  if (version !== requests.tracking) return false;
  // A lost response can consume the last unit, leaving nothing to retry in the basket.
  if (key && recovered_order && key === checkoutAttempt?.key && !state.busy) {
    state.selectedOrder = recovered_order;
    if (checkoutAttempt.cart === JSON.stringify(state.cart)) {
      state.cart = {};
      $("#checkout-form").reset();
      renderCart();
    }
    checkoutAttempt = null;
    storage.set(attemptKey,null);
    $("#checkout-error").hidden = true;
    toast("Your earlier checkout was saved. Here is the order.");
  }
  state.orderIds = orders.map(order => order.id);
  for (const order of orders) rememberOrder(order);
  if (!state.orderIds.includes(state.selectedOrder)) state.selectedOrder = state.orderIds[0] || null;
  updateOrderCount();
  return true;
}
let loadingTracking = false;
async function loadTracking() {
  const version = ++requests.tracking;
  loadingTracking = true;
  try {
    await fetchTracking(version);
  } finally {
    if (version===requests.tracking) loadingTracking=false;
  }
}
async function fetchTracking(version) {
  try {
    if (!(await syncOrders(version))) return;
  } catch (error) {
    if (version === requests.tracking) $("#tracking-detail").innerHTML = errorPanel(error, "tracking");
    return;
  }
  renderOrderList();
  if (!state.selectedOrder) {
    const html = `<div class="empty-state first-order">
      <div class="menu-preview" aria-hidden="true">
        <img src="/assets/images/bowl.webp" width="98" height="98" alt="">
        <img src="/assets/images/margherita.webp" width="98" height="98" alt="">
        <img src="/assets/images/burger.webp" width="98" height="98" alt="">
      </div>
      <h2>No orders yet</h2>
      <p>${isAdmin ? "New customer orders will appear here." : "Choose a kitchen to start your first order."}</p>
      ${isAdmin ? '<button class="button primary" data-view="kitchen">Open kitchen</button>'
        : `<a class="button primary" href="#kitchens">Browse kitchens ${icon("arrow")}</a>`}
    </div>`;
    setHTMLIfChanged("#tracking-detail", html);
    return;
  }
  const selected = state.selectedOrder;
  const displayed = $("#tracking-detail [data-tracked-order]")?.dataset.trackedOrder;
  if (displayed && displayed !== selected)
    setHTMLIfChanged("#tracking-detail", '<p class="loading-panel">Loading order…</p>');
  try {
    const result = await api("/api/orders/" + selected);
    if (selected !== state.selectedOrder || version !== requests.tracking) return;
    renderTracking(result.order, result.warnings);
  } catch (error) {
    if (selected === state.selectedOrder && version === requests.tracking)
      $("#tracking-detail").innerHTML = errorPanel(error, "tracking");
  }
}
function orderLines(order) {
  const quote = order.quote;
  const kitchens = quote.restaurant_ids || [quote.restaurant_id];
  return kitchens.map(id => {
    const ticket = order.kitchen?.tickets?.find(t => t.restaurant_id === id);
    const heading = kitchens.length > 1
      ? `<h4 class="kitchen-progress">${escapeHTML(restaurantName(id))}
           <span>${escapeHTML(label(order.stage === "CANCELLED" ? "cancelled" : ticket?.status || "pending"))}</span></h4>` : "";
    return heading + quote.items.filter(item => (item.restaurant_id || quote.restaurant_id) === id)
      .map(item => {
        const photo = item.photo || (menuImages[item.menu_item_id] && "/assets/images/" + menuImages[item.menu_item_id] + ".webp");
        return `<div class="summary-line"><span>
          ${photo ? `<img alt="" width="40" height="40" src="${esc(photo)}">` : ""}
          <span>${item.quantity} × ${escapeHTML(item.name)}${optionLabel(item)}</span></span><span>${money(item.line_total)}</span></div>`;
      }).join("");
  }).join("");
}
function renderTracking(order, warnings) {
  const stages = ["ACCEPTED", "PREPARING", "READY", "ON_THE_WAY", "DELIVERED"];
  const index = stages.indexOf(order.stage);
  const tickets = order.kitchen?.tickets || [];
  const ready = tickets.filter(t => t.status === "READY").length;
  const titles = {
    CANCELLED: "Order cancelled.",
    CANCELLING: "Cancellation pending.",
    PENDING: "Order saved. Confirmation pending.",
    ACCEPTED: order.quote.restaurant_ids?.length > 1 ? "Your kitchens have your order." : "Your kitchen has your order.",
    PREPARING: ready ? `${ready} of ${tickets.length} kitchens ready.` : "Something good is cooking.",
    READY: "Freshly made. Ready to go.",
    ON_THE_WAY: "Your food is on the move.",
    DELIVERED: "Delivered. Enjoy every bite.",
    STATUS_UNAVAILABLE: "We’re checking on your order.",
  };
  if (isAdmin) Object.assign(titles,{
    ACCEPTED:"New order received.", PREPARING:"Preparation in progress.", READY:"Ready for pickup.",
    ON_THE_WAY:"Out for delivery.", DELIVERED:"Order delivered."
  });
  const timeline = stages
    .map(
      (s, i) =>
        '<div class="timeline-step ' +
        (i <= index ? "done" : "") +
        " " +
        (i === index ? "current" : "") +
        '"' + (i === index ? ' aria-current="step"' : "") + '><span class="step-dot">' +
        (i <= index ? icon("check") : i + 1) +
        "</span>" +
        escapeHTML(label(s)) +
        "</div>",
    )
    .join("");
  const cancelled = order.stage === "CANCELLED";
  const cancelling = order.stage === "CANCELLING";
  const canCancel = !cancelled && !cancelling && ["ACCEPTED", "PENDING"].includes(order.stage) &&
    (!order.kitchen || order.kitchen.status === "ACCEPTED");
  const action = canCancel ? `<button type="button" class="cancel-button" data-cancel="${order.id}">Cancel order</button>` : "";
  const html =
    '<article class="panel" data-tracked-order="' +
    order.id +
    '"><div class="tracking-header"><div><div class="order-number">Order #' +
    shortId(order.id) +
    "</div><h2>" +
    titles[order.stage] +
    '</h2><p class="muted">' +
    escapeHTML(order.quote.restaurant_name) +
    " · " + shortDate.format(new Date(order.created_at)) + " at " +
    timeLabel(order.created_at) +
    "</p></div>" +
    statusPill(order.stage) +
    "</div>" +
    (warnings.length
      ? '<div class="tracking-note">' +
        warnings.map(escapeHTML).join("<br>") +
        "</div>"
      : "") +
    (index >= 0 ? journeyScene(order, index) : "") +
    (isAdmin && !cancelled && !cancelling ? '<div class="order-tools"><button data-view="kitchen">Kitchen tickets</button><button data-view="delivery">Delivery desk</button></div>' : "") +
    (cancelled || cancelling
      ? '<p class="cancelled-note">' + (cancelled ? "All items in this order were cancelled." : "Retry to finish cancelling all items.") + '</p>'
      : '<div class="timeline" aria-label="Order progress">' + timeline + '</div>') +
    '<div class="order-summary"><div><h3>' + (isAdmin ? "Order items" : "Your order") + '</h3>' +
    orderLines(order) +
    '<div class="summary-line muted"><span>Delivery</span><span>' +
    money(order.quote.delivery_fee) +
    '</span></div><div class="summary-line"><strong>' + (cancelled ? "Original total" : "Total") + '</strong><strong>' +
    money(order.quote.total) +
    '</strong></div></div><div><h3>Delivery details</h3><div class="summary-value">' +
    escapeHTML(order.customer) +
    '</div><div class="summary-value">' +
    escapeHTML(order.address) + noteLabel("Kitchen",order.quote.kitchen_note) + noteLabel("Courier",order.quote.delivery_note) +
    (cancelled || cancelling ? "" : '</div><div class="summary-label">COURIER</div><div class="summary-value">' +
    escapeHTML(order.delivery?.courier || "Waiting for assignment") +
    '</div><div class="summary-label">KITCHEN / DELIVERY</div><div class="summary-value">' +
    escapeHTML(label(order.kitchen?.status || "unavailable")) +
    " / " +
    escapeHTML(label(order.delivery?.status || "unavailable"))) +
    "</div></div></div>" +
    (!isAdmin && (cancelled || order.stage==="DELIVERED")
      ? `<button class="button primary reorder-button" data-repeat="${order.id}">Order again ${icon("bag")}</button>` : "") +
    reviewActions(order) +
    (cancelling ? `<button class="button primary retry-button" data-cancel="${order.id}">Retry cancellation</button>`
      : order.status === "PENDING"
      ? '<button class="button primary retry-button" data-retry-order="' +
        order.id +
        '">Retry confirmation</button>'
      : "") +
    '<div class="tracking-foot"><span>' + (cancelled ? "Cancelled" : order.stage==="DELIVERED" ? "Order complete" : "Refreshes every 5 seconds while this view is open.") +
    '</span>' + action + '</div></article>';
  const before = $("#tracking-detail [data-tracked-order]");
  const lastStep = before?.dataset.trackedOrder === order.id
    ? before.querySelectorAll(".timeline-step.done").length : 0;
  setHTMLIfChanged("#tracking-detail", html);
  if (before !== $("#tracking-detail [data-tracked-order]")) animateJourney(lastStep, index);
  if (!before)
    animateChange($("#tracking-detail"), [{opacity: .3, transform: "translateY(10px)"}, {opacity: 1, transform: "none"}], 265);
  const completed = document.querySelectorAll(".timeline-step.done");
  for (let i = lastStep; i < completed.length; i++) {
    const step = completed[i];
    const delay = 95 * (i - lastStep);
    animateChange(step.querySelector(".step-dot"), [
      { opacity: .35, transform: "scale(.55)" }, { opacity: 1, transform: "none" },
    ], 280, delay);
    animateChange(step.querySelector("svg"), [{opacity: 0}, {opacity: 1}], 150, delay + 90);
  }
}
const restaurantName = (id) =>
  state.restaurants.find((r) => r.id === id)?.name ||
  { r1: "Ember & Dough", r2: "The Green Table", r3: "Bun Theory", r4:"Köz Ocakbaşı", r5:"Döner Sokak", r6:"Golden Roost", r7:"Moka Atelier", r8:"Nori House" }[id] ||
  id;
// A manual refresh or an action can overtake a background status check.
const requests = { tracking: 0, kitchen: 0, delivery: 0, system: 0 };
// Compare only the visible board. A background poll with identical data
// must not replay transitions or disturb the user's current control.
function updateBoard(selector, html, key) {
  const board = $(selector);
  if (rendered.get(board) === html && !board.querySelector(".error-panel")) return;
  const items = "[data-" + key + "]";
  const old = new Map();
  if (board.getClientRects().length) {
    for (const item of board.querySelectorAll(items)) {
      const rect = item.getBoundingClientRect();
      old.set(item.dataset[key], {rect, stage: item.dataset.stage});
    }
  }
  const focus = document.activeElement.closest(items)?.dataset[key];
  setHTMLIfChanged(selector, html);
  if (!old.size) return;
  for (const item of board.querySelectorAll(items)) {
    const id = item.dataset[key];
    const previous = old.get(id);
    if (focus === id) item.querySelector("button,select")?.focus({preventScroll: true});
    const rect = item.getBoundingClientRect();
    if (rect.top > innerHeight || rect.bottom < 0) continue;
    if (!previous) {
      animateChange(item, [{opacity: .35, transform: "translateY(-12px)"}, {opacity: 1, transform: "none"}], 260);
    } else if (previous.stage !== item.dataset.stage) {
      const dx = previous.rect.left - rect.left;
      const dy = Math.max(-70, Math.min(70, previous.rect.top - rect.top));
      animateChange(item, [
        {transform: `translate(${dx}px,${dy}px) scale(.96)`, opacity: .65},
        {transform: "none", opacity: 1},
      ], 380);
      animateChange(item.querySelector(".status-pill,.ticket-ready"), [
        {transform: "scale(.8)"}, {transform: "none"},
      ], 240, 100);
    }
  }
}
const columns = [
  ["ACCEPTED", "Accepted", "receipt", "PREPARING", "Start preparing", "New orders will appear here."],
  ["PREPARING", "Preparing", "kitchen", "READY", "Mark ready", "No dishes in preparation."],
  ["READY", "Ready", "check", null, null, "No orders marked ready yet."],
];
function renderKitchen() {
  const tickets = state.tickets;
  const html = columns.map(([status,title,symbol,next,action,hint]) => {
    const group = tickets.filter(t => t.status === status);
    const slips = group.map(t => {
      const control = next
        ? `<button class="button primary" data-kitchen-order="${t.order_id}" data-status="${next}">${action}${icon("arrow")}</button>`
        : `<div class="ticket-ready">${icon("check")}Preparation complete</div>`;
      return `<article class="ticket-card" data-ticket="${t.order_id}" data-stage="${status}">
        <div class="ticket-title"><strong>#${shortId(t.order_id)}</strong><small>${icon("clock")}${timeLabel(t.created_at)}</small></div>
        <h3>${escapeHTML(restaurantName(t.restaurant_id))}</h3>
        <ul>${t.items.map(item => `<li><b>${item.quantity} ×</b>${escapeHTML(item.name)}${optionLabel(item)}</li>`).join("")}</ul>
        ${noteLabel("Kitchen note", t.note)}${control}
      </article>`;
    }).join("");
    return `<section class="kanban-column" data-column="${status}">
      <div class="column-heading">${icon(symbol)}<h2>${title}</h2><span class="count">${group.length}</span></div>
      ${slips || `<div class="column-empty">${hint}</div>`}
    </section>`;
  }).join("");
  const link = tickets.length
    ? '<a class="next-link" href="#delivery">Open delivery desk' + icon("arrow") + '</a>'
    : '<button class="next-link" data-view="tracking">Review orders' + icon("arrow") + '</button>';
  updateBoard("#kitchen-board", html + link, "ticket");
}
async function loadKitchen() {
  const version = ++requests.kitchen;
  try {
    const { tickets } = await api("/api/kitchen");
    if (version !== requests.kitchen) return;
    state.tickets = tickets;
    renderKitchen();
  } catch (error) {
    if (version !== requests.kitchen) return;
    $("#kitchen-board").innerHTML = errorPanel(error, "kitchen");
  }
}

const deliverySteps = {
  WAITING: ["ASSIGNED", "Assign courier"],
  ASSIGNED: ["PICKED_UP", "Pick up order"],
  PICKED_UP: ["DELIVERED", "Mark delivered"],
};
function deliveryRow(d) {
  const step = deliverySteps[d.status];
  const restaurants = d.restaurant_ids || [d.restaurant_id];
  const stops = restaurants.map(id => {
    const status = state.pickupStatus.get(d.order_id + ":" + id);
    const progress = status && ["WAITING", "ASSIGNED"].includes(d.status)
      ? `<small data-progress="${escapeHTML(status)}">${escapeHTML(label(status))}</small>` : "";
    return `<strong>${icon("kitchen")}${escapeHTML(restaurantName(id))}${progress}</strong>`;
  }).join("");
  const action = step
    ? `<button class="button primary" data-delivery-order="${d.order_id}" data-status="${step[0]}">${step[1]}${icon("arrow")}</button>`
    : `<div class="ticket-ready">${icon("check")}Delivered</div>`;
  const courier = d.status === "WAITING"
    ? `<label for="courier-${d.order_id}">Available courier</label>
      <select id="courier-${d.order_id}" data-courier="${d.order_id}">
        ${state.couriers.map(c => `<option>${escapeHTML(c)}</option>`).join("")}
      </select>`
    : `<span class="driver">${icon("courier")} ${escapeHTML(d.courier || "Not assigned")}</span>`;
  return `<article class="delivery-card" data-delivery="${d.order_id}" data-stage="${d.status}">
    <div class="delivery-id"><h3>#${shortId(d.order_id)}</h3>${statusPill(d.status)}</div>
    <div class="stops">
      ${stops}
      <span>${icon("pin")}${escapeHTML(d.address)}</span>${noteLabel("Courier note",d.note)}
    </div>
    <div class="driver-control">${courier}</div>${action}
  </article>`;
}
const courierChoices = new Map();
$("#delivery-board")?.addEventListener("change", ({target}) => {
  if (target.dataset.courier) courierChoices.set(target.dataset.courier, target.value);
});
function renderDeliveries() {
  const done = state.deliveries.filter(d => d.status === "DELIVERED").length;
  const counts = { all: state.deliveries.length, active: state.deliveries.length - done, done };
  for (const button of document.querySelectorAll("#delivery-filters button")) {
    const filter = button.dataset.filter;
    button.disabled = false;
    button.setAttribute("aria-pressed", String(filter === state.deliveryFilter));
    button.textContent = ({all:"All", active:"Active", done:"Delivered"})[filter] + " (" + counts[filter] + ")";
  }
  const deliveries = state.deliveries.filter(d => state.deliveryFilter === "all" ||
    (d.status === "DELIVERED") === (state.deliveryFilter === "done"));
  const html = deliveries.length ? deliveries.map(deliveryRow).join("")
    : counts.all ? empty("No matching deliveries", "Choose All to see every delivery.")
    : empty("No deliveries yet", "Place an order to start a delivery.", true);
  updateBoard("#delivery-board", html, "delivery");
  for (const el of document.querySelectorAll("[data-courier]")) {
    const value = courierChoices.get(el.dataset.courier);
    if (state.couriers.includes(value) && el.value !== value) el.value = value;
  }
}
async function loadDeliveries() {
  const version = ++requests.delivery;
  try {
    // Pickup status is supplementary. Keep the delivery desk usable during a kitchen outage.
    const [{ deliveries, couriers }, { tickets }] = await Promise.all([
      api("/api/deliveries"), api("/api/kitchen").catch(() => ({ tickets: [] })),
    ]);
    if (version !== requests.delivery) return;
    state.pickupStatus = new Map(tickets.map(t =>
      [t.order_id.split("-")[0] + ":" + t.restaurant_id, t.status]));
    state.deliveries = deliveries;
    state.couriers = couriers;
    for (const id of courierChoices.keys()) {
      if (!deliveries.some(d => d.order_id === id && d.status === "WAITING")) courierChoices.delete(id);
    }
    if (!document.activeElement.matches("[data-courier]")) renderDeliveries();
  } catch (error) {
    if (version !== requests.delivery) return;
    document.querySelectorAll("#delivery-filters button").forEach(button => button.disabled = true);
    $("#delivery-board").innerHTML = errorPanel(error, "delivery");
  }
}
function setHTMLIfChanged(selector, html) {
  const el = $(selector);
  if (rendered.get(el) !== html || el.querySelector(".error-panel")) {
    el.innerHTML = html;
    rendered.set(el, html);
  }
}
const rendered = new WeakMap();
async function loadHealth() {
  const version = ++requests.system;
  const descriptions = {
    restaurant: "Menus, authoritative prices, and kitchen tickets.",
    order: "Checkout snapshots and retryable coordination.",
    delivery: "Courier assignment and delivery progress.",
  };
  try {
    const data = await api("/api/system");
    if (version !== requests.system) return;
    document.querySelectorAll(".servers rect").forEach((node, i) => {
      node.classList.toggle("offline", data.services[i]?.status !== "ok");
    });
    const available = data.services.filter(s => s.status === "ok").length;
    const online = available === data.services.length;
    const summary = available + " of " + data.services.length + " services online";
    if ($("#service-count").textContent !== summary) $("#service-count").textContent = summary;
    const serviceIcons = { restaurant: "kitchen", order: "receipt", delivery: "bike" };
    $("#nav-status").className =
      "nav-status " + (online ? "online" : "offline");
    $("#nav-status").title = online
      ? "All three services are online"
      : "One or more services are unavailable";
    $("#health-cards").innerHTML = data.services
      .map(
        (s) =>
          '<article class="panel health-card"><div class="health-top">' +
          icon(serviceIcons[s.name]) + statusPill(s.status === "ok" ? "ONLINE" : "unavailable") +
          "</div><h2>" +
          escapeHTML(s.name) +
          "</h2><p>" +
          descriptions[s.name] +
          '</p><div class="health-latency">Health request <strong>' +
          (s.latency_ms === null ? "Unavailable" : s.latency_ms + " ms") +
          "</strong></div></article>",
      )
      .join("");
  } catch (error) {
    if (version !== requests.system) return;
    document.querySelectorAll(".servers rect").forEach(node => node.classList.add("offline"));
    $("#nav-status").className = "nav-status offline";
    $("#service-count").textContent = "Service status unavailable";
    $("#health-cards").innerHTML = errorPanel(error, "system");
  }
}
async function perform(button, task) {
  if (button.disabled) return;
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
  try {
    await task();
  } catch (error) {
    toast(error.message, true);
  } finally {
    button.removeAttribute("aria-busy");
    if (button.isConnected) button.disabled = false;
  }
}
document.addEventListener("click", async (event) => {
  const button = event.target.closest("button");
  if (!button) return;
  const d = button.dataset;
  if (d.view === "tracking" && isAdmin) switchDesk("orders");
  if (d.view) await setView(d.view);
  if (d.reload) {
    if (d.reload === "discover") await loadRestaurants();
    else await setView(d.reload, false);
  }
  if (d.restaurant) await openMenu(d.restaurant);
  if (d.add) changeQuantity(d.add, 1, true);
  if (d.quantity) changeQuantity(d.quantity, Number(d.delta));
  if (d.filter && d.filter !== state.deliveryFilter) {
    state.deliveryFilter = d.filter;
    renderDeliveries();
    animateChange($("#delivery-board"), [{opacity: .4, transform: "translateY(6px)"}, {opacity: 1, transform: "none"}], 230);
  }
  if (d.cancel) confirmCancellation(d.cancel);
  if (d.order) {
    state.selectedOrder = d.order;
    await loadTracking();
    revealOrder();
  }
  if (d.kitchenOrder)
    await perform(button, async () => {
      await api("/api/kitchen/" + d.kitchenOrder, "PATCH", {
        status: d.status,
      });
      await loadKitchen();
      toast(
        d.status === "READY"
          ? "This kitchen’s dishes are ready."
          : "The kitchen has started preparing.",
      );
    });
  if (d.deliveryOrder)
    await perform(button, async () => {
      const payload = { status: d.status };
      if (d.status === "ASSIGNED")
        payload.courier = $('[data-courier="' + d.deliveryOrder + '"]').value;
      await api("/api/deliveries/" + d.deliveryOrder, "PATCH", payload);
      await loadDeliveries();
      toast(
        d.status === "DELIVERED"
          ? "Delivery complete."
          : "Delivery updated: " + label(d.status) + ".",
      );
    });
  if (d.retryOrder)
    await perform(button, async () => {
      const result = await api(
        "/api/orders/" + d.retryOrder + "/retry",
        "POST",
        {},
      );
      await loadTracking();
      toast(
        result.warnings.length
          ? result.warnings.join(" ")
          : "Your order is confirmed.",
        result.warnings.length > 0,
      );
    });
});
$("#checkout-form").addEventListener("submit", checkout);
$("#toast-close").addEventListener("click", () => ($("#toast").hidden = true));
$("#more-kitchens").addEventListener("click", () => marketHome());
$("#prev-feature").addEventListener("click", () => showFeature(-1));
$("#next-feature").addEventListener("click", () => showFeature(1));
$("#featured-menu").addEventListener("click", () => openMenu(state.restaurants[feature].id));
hero.addEventListener("keydown", (event) => {
  if (event.altKey || event.ctrlKey || event.metaKey) return;
  if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
    event.preventDefault();
    showFeature(event.key === "ArrowRight" ? 1 : -1);
  }
});
let swipe;
hero.addEventListener("pointerdown", (event) => {
  swipe = event.pointerType === "touch" && event.isPrimary &&
    !event.target.closest("button,a") ? event : null;
});
hero.addEventListener("pointercancel", () => { swipe = null; });
hero.addEventListener("pointerup", (event) => {
  if (swipe?.pointerId !== event.pointerId) return;
  const dx = event.clientX - swipe.clientX;
  const dy = event.clientY - swipe.clientY;
  swipe = null;
  if (Math.abs(dx) > Math.max(48, Math.abs(dy) * 1.5)) showFeature(dx < 0 ? 1 : -1);
});
$("#sort").addEventListener("change", () => {
  const oldPositions = new Map([...document.querySelectorAll("[data-restaurant]")]
    .map(card => [card.dataset.restaurant, card.getBoundingClientRect()]));
  $("#sort").classList.toggle("sorted", $("#sort").value !== "default");
  renderRestaurants();
  renderCart();
  for (const card of document.querySelectorAll("[data-restaurant]")) {
    const from = oldPositions.get(card.dataset.restaurant);
    const to = card.getBoundingClientRect();
    if (from) animateChange(card, [
      {transform: `translate(${from.x - to.x}px,${from.y - to.y}px)`},
      {transform: "none"},
    ], 320);
  }
});
for (const selector of ["#header-basket", "#mobile-basket"]) {
  $(selector).addEventListener("click", () => visitBasket());
}
for (const [id, load] of Object.entries({
  kitchen: loadKitchen, delivery: loadDeliveries, system: loadHealth,
})) {
  const refresh = $("#refresh-" + id);
  refresh?.addEventListener("click", () => {
    animateChange(refresh.querySelector("svg"), [{transform: "rotate(-270deg)"}, {transform: "none"}], 540);
    perform(refresh, load);
  });
}
document.querySelectorAll('a[href="#discover"]').forEach((a) =>
  a.addEventListener("click", (e) => {
    e.preventDefault();
    setView("discover");
  }),
);
function route() {
  const hash = location.hash.slice(1);
  if (!isAdmin && hash.startsWith("menu-")) {
    setView("discover",false,false);
    openMenu(hash.slice(5),false);
    return;
  }
  if (!isAdmin && (hash==="kitchens" || hash==="discover" || !hash)) marketHome(false);
  if (hash === "main" || hash === "kitchens") {
    if (hash === "kitchens" && state.view !== "discover") setView("discover", false, false);
    goTo($("#" + hash));
    return;
  }
  setView(hash, true, false);
}
window.addEventListener("hashchange", route);
setInterval(async () => {
  if (document.hidden || state.refreshBusy || state.busy || state.view === "discover") return;
  state.refreshBusy = true;
  try {
    if (state.view === "tracking" && !loadingTracking && !$(".tracking-layout").hidden) await loadTracking();
    if (state.view === "kitchen") await loadKitchen();
    if (state.view === "delivery") await loadDeliveries();
    if (state.view === "system") await loadHealth();
  } finally {
    state.refreshBusy = false;
  }
}, 5000);
function init() {
  updateOrderCount();
  renderCart();
  const hash = location.hash.slice(1);
  if (hash === "main" || hash === "kitchens") route();
  else setView(hash, false, false);
  loadRestaurants();
  startStore();
  if (isAdmin && state.view !== "system") loadHealth();
  if (accountId && state.view !== "tracking") syncOrders(requests.tracking).catch(() => {});
}
