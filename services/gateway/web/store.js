"use strict";

const modal = $("#store-dialog");
const panel = $("#store-content");
const esc = escapeHTML;
let profile = {favorites: [], addresses: [], events: []};
let ratings = {};
let profileVersion = 0;
const heart = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20.8 5.3a5.6 5.6 0 0 0-8 0l-.8.9-.9-.9a5.6 5.6 0 0 0-8 8L12 22l8.8-8.7a5.6 5.6 0 0 0 0-8Z"/></svg>';
const savedOnly = $("#saved-only");
savedOnly.innerHTML = heart;
const allDishes = () => [...state.menus.values()].flat();
const isSaved = id => profile.favorites.includes(id);
const dishById = id => allDishes().find(m => m.id === id);
const totalUnits = id => Object.entries(state.cart).reduce((sum,[key,n]) => sum + (key.split("~")[0] === id ? n : 0), 0);
const optionLabel = item => item.options?.length ? `<small class="choices">${esc(item.options.join(" · "))}</small>` : "";
const noteLabel = (caption, text) => text ? `<p class="note-line"><b>${caption}</b> ${esc(text)}</p>` : "";
function variant(key) {
  const [id, ...extras] = key.split("~");
  const dish = dishById(id);
  if (!dish) return null;
  // A different category must never silently replace a saved extra.
  const options = extras.map(value => Object.keys(dish.options).find(name => encodeURIComponent(name) === value));
  if (options.some(x => !x)) return null;
  const price = options.reduce((v, name) => v + dish.options[name], dish.price);
  return {...dish, id:key, menu_item_id:id, options, price};
}
function purchaseLine([key, quantity]) {
  const item = variant(key);
  return {menu_item_id:item.menu_item_id, quantity, options:item.options, expected_price:item.price};
}
function showPanel(inner) {
  panel.innerHTML = inner;
  $("#store-error").hidden = true;
  if (!modal.open) {
    modal.showModal();
    animateChange(modal, [{transform:"translateY(14px)",opacity:0},{transform:"none",opacity:1}],250);
  }
  modal.scrollTop = 0;
}
function showProblem(error) {
  if (!modal.open) return toast(error.message, true);
  $("#store-error").textContent = error.message;
  $("#store-error").hidden = false;
  $("#store-error").scrollIntoView({block:"nearest"});
}
function favoriteButton(item) {
  return `<button type="button" class="save-heart" data-favorite="${item.id}" aria-label="Favourite ${esc(item.name)}" aria-pressed="${isSaved(item.id)}">${heart}</button>`;
}
function paintProfile() {
  for (const el of document.querySelectorAll("[data-favorite]"))
    el.setAttribute("aria-pressed",String(isSaved(el.dataset.favorite)));
  const unread = profile.events.filter(e => !e.seen).length;
  if (!accountId) return;
  $("#unread").hidden = !unread;
  $("#unread").textContent = unread;
  $("#notifications").setAttribute("aria-label",unread ? "Notifications, "+unread+" unread" : "Notifications");
  if (isAdmin) return;
  const select = $("#saved-addresses");
  const options = '<option value="">Choose a saved address</option>' + profile.addresses.map(a =>
    `<option value="${a.id}">${esc(a.label)} · ${esc(a.address)}</option>`).join("");
  setHTMLIfChanged("#saved-addresses",options);
  select.hidden = !profile.addresses.length;
}
let latestNotice;
async function updateProfile(payload) {
  if (!accountId) return;
  const version = ++profileVersion;
  const result = await api(isAdmin ? "/api/admin/notifications" : "/api/profile",payload ? "POST" : "GET",payload);
  if (version !== profileVersion) return;
  profile = {...profile, ...result};
  const newest = profile.events[0];
  if (latestNotice !== undefined && newest?.id > latestNotice && !newest.seen && !payload && !modal.open && !state.busy) {
    toast(`${newest.message} · #${shortId(newest.order_id)}`);
    animateChange($("#notifications"),[{transform:"rotate(-14deg)"},{transform:"rotate(14deg)"},{transform:"none"}],430);
  }
  latestNotice = newest?.id || 0;
  paintProfile();
}
async function updateRatings() {
  ratings = (await api("/api/reviews")).ratings;
  if (state.restaurant && marketMode!=="home") refreshDishes();
}
function refreshDishes() {
  renderMenu();
  renderCart();
}
function clearFilters() {
  for (const sel of ["#dish-search","#dish-category","#dish-price"]) $(sel).value="";
  savedOnly.ariaPressed="false";
}
let loadingMenus;
async function searchDishes() {
  menuPage=1;
  if (!state.restaurant) return;
  try {
    if (marketMode==="results" && state.menus.size < state.restaurants.length) {
      $("#menu-items").innerHTML='<p role="status" class="loading-panel">Searching menus…</p>';
      if (!loadingMenus) loadingMenus = Promise.all(state.restaurants.filter(r=>!state.menus.has(r.id))
        .map(r=>api("/api/restaurants/"+r.id+"/menu"))).finally(()=>{loadingMenus=null;});
      for (const menu of await loadingMenus) state.menus.set(menu.restaurant.id,menu.items);
    }
    refreshDishes();
  } catch(error) {
    $("#menu-items").innerHTML='<button class="text-action" id="retry-menus">Could not load menus. Try again</button>';
    $("#retry-menus").onclick=searchDishes;
  }
}
for (const sel of ["#dish-search","#dish-category","#dish-price"])
  $(sel).addEventListener("input",searchDishes);
savedOnly.onclick = () => {
  if (!accountId) return showAccount();
  savedOnly.ariaPressed = String(savedOnly.ariaPressed!=="true");
  searchDishes();
};
const categoryLabels = {meat:"Meat",chicken:"Chicken",doner:"Döner",coffee:"Coffee",sushi:"Sushi",ramen:"Ramen",bakery:"Bakery",pizza:"Pizza",pasta:"Pasta",drink:"Drinks",bowl:"Bowls",toast:"Toast",fruit:"Fruit bowls",fries:"Sides",burger:"Burgers",dessert:"Desserts",other:"Other"};
for (const [value,text] of Object.entries(categoryLabels)) $("#dish-category").add(new Option(text,value));
function matchesCategory(dish,id) {
  if (!id || dish.category===id) return true;
  if (id==="coffee" && dish.category==="drink") return /coffee|latte|espresso/i.test(dish.name);
  return id==="chicken" && /chicken/i.test(dish.name);
}
function menuResults() {
  const global=marketMode==="results";
  const normalize=text=>text.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g,"").replaceAll("ı","i");
  const search=normalize((global?query:$("#dish-search")).value.trim());
  const category=$("#dish-category").value;
  const price=$("#dish-price").value;
  const favorites=savedOnly.ariaPressed==="true";
  for (const option of $("#dish-category").options)
    option.hidden=!global && !!option.value && !state.menu.some(m=>matchesCategory(m,option.value));

  const rows=(global ? allDishes() : state.menu).filter(m =>
    matchesCategory(m,category) && (!Number(price) || m.price<=Number(price)) &&
    (!favorites || isSaved(m.id) || isSaved(m.restaurant_id)) &&
    normalize([m.name,m.description,restaurantName(m.restaurant_id),categoryLabels[m.category]].join(" ")).includes(search));
  if (["asc","desc"].includes(price)) rows.sort((a,b)=>(a.price-b.price)*(price==="asc"?1:-1));
  $("#menu-title").textContent = global ? categoryLabels[category] || (favorites ? "Favourites" : "Search results") : "Our menu";
  $("#menu-cuisine").textContent = global ? favorites ? "Your saved dishes and restaurants." : "Matching dishes across restaurants." : state.restaurant.description;
  $("#menu-count").textContent = rows.length + (rows.length===1?" item":" items");
  $("#menu-items").innerHTML = pagedDishes(rows).map(m=>{
    const name=esc(m.name), rating=ratings[m.id];
    return `<article class="food-card">
      <button class="food-photo" type="button" data-dish="${m.id}" aria-label="View ${name}"><img src="${esc(m.photo)}" alt="" width="140" height="120" loading="lazy" decoding="async"></button>
      <div class="food-info">
        ${global?`<button class="dish-restaurant" data-open-shop="${m.restaurant_id}">${esc(restaurantName(m.restaurant_id))} ↗</button>`:""}
        <h3><button type="button" data-dish="${m.id}">${name}</button></h3>
        <p>${esc(m.description)}</p>
        <span class="price">${money(m.price)}</span><span data-count="${m.id}" class="dish-count" hidden></span>
        <div class="dish-meta"><button class="text-action" data-dish="${m.id}">${m.available?"Customise":"Details"}</button>
        ${rating?`<button data-dish="${m.id}" class="rating">★ ${rating.average} (${rating.count})</button>`:""}
        ${m.stock > 0 && m.stock < 6 ? `<small>${m.stock} left</small>`:""}</div>
      </div>
      <div class="dish-actions">${favoriteButton(m)}
      <button class="add-button" data-add="${m.id}" aria-label="Add ${name}" ${m.available?"":"disabled"}>${m.available?icon("plus"):"Sold out"}</button></div>
    </article>`;
  }).join("") || '<div class="empty-state"><h3>No matching dishes</h3><p>Try another search or add a favourite.</p><button type="button" class="button secondary" id="clear-filters">Clear filters</button></div>';
}
async function openDish(id) {
  const m = dishById(id);
  if (!m) return;
  showPanel(`<img class="product-hero" src="${esc(m.photo)}" alt="">
    <div class="account-body"><small>${esc(restaurantName(m.restaurant_id))}</small><h2 id="store-title">${esc(m.name)}</h2>
    <p class="muted">${esc(m.description)}</p>
    <form id="extras-form"><fieldset ${!m.available?"disabled":""}><legend>Make it yours</legend>
    ${Object.entries(m.options).map(([name,price])=>`<label class="option-line"><input type="checkbox" value="${encodeURIComponent(name)}">${esc(name)}<span>${price?"+"+money(price):"Free"}</span></label>`).join("")}
    </fieldset><button class="button primary checkout" ${m.available?"":"disabled"}></button></form>
    <h3 class="reviews-title">Verified reviews</h3><div id="dish-comments">Loading reviews…</div></div>`);
  const form=$("#extras-form"), area=$("#dish-comments");
  const key=()=>[id,...Array.from(form.querySelectorAll(":checked"),el=>el.value)].join("~");
  form.onchange=()=>{ form.querySelector("button").textContent=m.available?"Add to basket · "+money(variant(key()).price):"Sold out"; };
  form.onchange();
  form.onsubmit=e=>{
    e.preventDefault();
    const changed=changeQuantity(key(),1);
    if (changed==="switch") return;
    if (changed) modal.close();
    else showProblem(new Error("Quantity limit reached. Check the available stock."));
  };
  try {
    const {reviews}=await api("/api/reviews/"+id);
    area.innerHTML=reviews.map(r=>`<div class="comment"><strong>${"★".repeat(r.rating)}</strong> · ${shortDate.format(new Date(r.created_at))}<p>${esc(r.comment)}</p></div>`).join("") || '<p class="muted">No reviews yet.</p>';
  } catch(e) { area.textContent=e.message; }
}

function selectAddress(id) {
  const saved=profile.addresses.find(a=>a.id===Number(id));
  if (!saved) return;
  $("#address").value=saved.address;
  $("#saved-addresses").value=id;
  validateField($("#address"));
}
$("#saved-addresses")?.addEventListener("change",e=>selectAddress(e.target.value));
$("#address").addEventListener("input",()=>{if ($("#saved-addresses")) $("#saved-addresses").value="";});
function addressBook(checkout, editId) {
  const entry=profile.addresses.find(a=>a.id===editId);
  showPanel(`<div class="account-body"><h2 id="store-title">Saved addresses</h2>
    ${profile.addresses.map(a=>`<div class="address-row"><strong>${esc(a.label)}</strong><p>${esc(a.address)}</p>
      ${checkout?`<button class="text-action" data-use="${a.id}">Use address</button>`:""}
      <button class="text-action" data-edit="${a.id}">Edit</button><button class="cancel-button" data-remove="${a.id}">Remove</button></div>`).join("")}
    <form id="new-address"><label for="address-label">${entry?"Edit label":"New address label"}</label>
      <input required id="address-label" placeholder="Home or work" maxlength="30" value="${esc(entry?.label)}">
      <label for="address-value">Delivery address</label>
      <textarea required minlength="8" maxlength="200" id="address-value">${esc(entry?.address ?? (checkout?$("#address").value:""))}</textarea>
      <button class="button primary checkout">${checkout?"Save & use address":"Save address"}</button>
    </form></div>`);
  for (const b of panel.querySelectorAll("[data-edit]")) b.onclick=()=>addressBook(checkout,+b.dataset.edit);
  for (const b of panel.querySelectorAll("[data-use]")) b.onclick=()=>{ selectAddress(b.dataset.use); modal.close(); };
  for (const b of panel.querySelectorAll("[data-remove]")) b.onclick=async()=>{
    if (b.textContent==="Remove") {b.textContent="Confirm removal";return;}
    try {await updateProfile({action:"remove",id:+b.dataset.remove}); addressBook(checkout);}
    catch(error) {showProblem(error);}
  };
  $("#new-address").onsubmit=async e=>{
    e.preventDefault();
    const submit=e.currentTarget.querySelector("button");
    submit.disabled=true;
    try {
      await updateProfile({action:"address",id:editId,label:$("#address-label").value,address:$("#address-value").value});
      if (checkout) {selectAddress(editId || profile.addresses[0].id); modal.close();}
      else addressBook(false);
    } catch(error) {showProblem(error);} finally {submit.disabled=false;}
  };
}
function reviewActions(order) {
  if (!order.can_review) return "";
  const items=new Map(order.quote.items.map(item=>[item.menu_item_id,item]));
  return `<div class="rate-order"><h3>Rate your dishes</h3>${[...items].map(([id,item])=>`<div class="split-title">${esc(item.name)}
    ${order.reviewed.includes(id)?"<small>Reviewed</small>":`<button class="text-action" data-rate="${id}" data-purchase="${order.id}">Review</button>`}
    </div>`).join("")}</div>`;
}
function reviewDish(button) {
  const {rate,purchase}=button.dataset;
  const title=button.parentElement.firstChild.textContent.trim();
  showPanel(`<div class="account-body"><h2 id="store-title">Rate your dish</h2><p>${esc(title)}</p>
    <form id="write-review"><fieldset><legend>Your rating</legend>
      <div class="stars">${[1,2,3,4,5].map(i=>`<label><input type="radio" name="rating" value="${i}" required aria-label="${i} stars"><span>★</span></label>`).join("")}</div>
    </fieldset><label for="feedback">Review (optional)</label>
    <textarea id="feedback" maxlength="500" rows="4" placeholder="What did you like?"></textarea>
    <p class="muted small">Your rating and comments will be public. Leave out personal information.</p>
    <button class="button primary checkout">Publish review</button></form></div>`);
  $("#write-review").onsubmit=async e=>{
    e.preventDefault();
    const form=e.currentTarget;
    form.querySelector("button").disabled=true;
    try {
      await api("/api/reviews","POST",{item_id:rate,order_id:purchase,rating:+new FormData(form).get("rating"),comment:$("#feedback").value});
      modal.close();
      toast("Review published.");
      await Promise.all([loadTracking(),updateRatings()]);
    } catch(error) {showProblem(error);} finally {form.querySelector("button").disabled=false;}
  };
}
async function notifications() {
  showPanel('<div class="account-body"><h2 id="store-title">Notifications</h2><div id="events">Loading updates…</div></div>');
  const events=$("#events");
  try {
    await updateProfile();
    events.innerHTML=profile.events.map(n=>`<button data-event="${n.order_id}" class="notification ${n.seen?"":"fresh"}">
      <strong>${esc(n.message)}</strong><small>#${shortId(n.order_id)} · ${shortDate.format(new Date(n.created_at))} · ${timeLabel(n.created_at)}</small></button>`).join("") ||
      "<p>Order updates will appear here.</p>";
    if (profile.events.some(n=>!n.seen)) await updateProfile({action:"read",id:profile.events[0].id});
  } catch(error) {showProblem(error);}
}
$("#notifications")?.addEventListener("click",notifications);
$("#address-book")?.addEventListener("click",()=>addressBook(true));
$("#my-addresses")?.addEventListener("click",()=>{accountMenu.open=false;addressBook(false);});
$("#my-favorites")?.addEventListener("click",async()=>{
  accountMenu.open=false;
  await setView("discover",false);
  clearFilters();
  showMarket("results");
  savedOnly.ariaPressed="true";
  await searchDishes();
  goTo($("#back-market"));
});
document.addEventListener("click",async e=>{
  const button=e.target.closest("button");
  if (!button) return;
  const d=button.dataset;
  if (d.dish) openDish(d.dish);
  if (d.openShop) openMenu(d.openShop);
  if (d.favorite) {
    if (!accountId) return showAccount();
    await perform(button,async()=>{
      const active=!isSaved(d.favorite);
      await updateProfile({action:"favorite",target:d.favorite,active});
      animateChange(button,[{transform:"scale(.8)"},{transform:"scale(1.15)"},{transform:"none"}],260);
      if (savedOnly.ariaPressed==="true") refreshDishes();
    });
  }
  if (d.event) {
    modal.close();
    resetOrderFilters();
    state.selectedOrder=d.event;
    if (isAdmin) switchDesk("orders");
    await setView("tracking");
    revealOrder();
  }
  if (d.rate) reviewDish(button);
  if (button.id==="clear-filters") {
    if (marketMode==="results") marketHome();
    else { clearFilters(); searchDishes(); }
  }
});
function startStore() {
  if (!isAdmin) updateRatings().catch(()=>{});
  if (!accountId) return;
  updateProfile().catch(error=>toast(error.message,true));
  setInterval(()=>{
    if (!document.hidden && !state.busy && !modal.open) updateProfile().catch(()=>{});
  },8000);
}
