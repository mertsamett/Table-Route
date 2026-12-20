"use strict";

function estimateText(r) {
  return deliveryTime(r)+" min"+(r.busy_minutes ? " · Busy (+"+r.busy_minutes+" min included)" : "");
}
const extraTime = $("#busy-minutes");
const busyToggle = $("#busy-toggle");
function paintBusy(restaurant) {
  if (!restaurant || !isAdmin) return;
  const minutes = restaurant.busy_minutes;
  $("#busy-control").hidden = false;
  busyToggle.ariaChecked = String(minutes > 0);
  if (minutes) extraTime.value = minutes;
  $("#busy-apply").hidden = true;
  $("#busy-summary").textContent = `New orders · ${deliveryTime(restaurant)} min` +
    (minutes ? ` (normally ${deliveryTime({delivery_minutes:restaurant.base_minutes})} min)` : "");
}
let savingTime = false;
async function saveEstimate(on) {
  if (savingTime || (on && !extraTime.reportValidity())) return;
  savingTime = true;
  busyToggle.disabled = extraTime.disabled = $("#busy-apply").disabled = true;
  try {
    const {restaurant} = await api("/api/admin/busy","PATCH",{minutes:on ? extraTime.valueAsNumber : 0});
    Object.assign(state.restaurants[0], restaurant);
    paintBusy(restaurant);
    toast(on ? "Updated the estimate for new orders." : "Normal delivery time restored.");
  } catch (error) { toast(error.message,true); }
  finally {
    savingTime = false;
    busyToggle.disabled = extraTime.disabled = $("#busy-apply").disabled = false;
  }
}
if (isAdmin) {
  busyToggle.onclick = () => saveEstimate(busyToggle.ariaChecked !== "true");
  extraTime.oninput = () => {
    $("#busy-apply").hidden = busyToggle.ariaChecked !== "true" ||
      extraTime.valueAsNumber === state.restaurants[0].busy_minutes;
  };
  $("#busy-apply").onclick = () => saveEstimate(true);
  extraTime.onkeydown = e => { if (e.key==="Enter") saveEstimate(true); };
}

let estimateVersion=0;
async function syncEstimates() {
  const version=++estimateVersion;
  try {
    const {restaurants}=await api("/api/restaurants");
    if (version!==estimateVersion || savingTime || state.busy || state.changingRestaurant) return;
    let changed=false;
    for (const r of restaurants) {
      const known=state.restaurants.find(shop=>shop.id===r.id);
      if (!known || (known.delivery_minutes===r.delivery_minutes && known.busy_minutes===r.busy_minutes)) continue;
      const {delivery_minutes, base_minutes, busy_minutes}=r;
      Object.assign(known,{delivery_minutes,base_minutes,busy_minutes});
      if (state.restaurant?.id===r.id) Object.assign(state.restaurant,{delivery_minutes,base_minutes,busy_minutes});
      for (const el of document.querySelectorAll("[data-estimate]"))
        if (el.dataset.estimate===r.id) el.textContent=estimateText(r);
      changed=true;
    }
    if (!changed) return;
    if (isAdmin) return paintBusy(state.restaurants[0]);
    const focused=document.activeElement.dataset.restaurant;
    renderRestaurants();
    if (focused) document.querySelector(`[data-restaurant="${focused}"]`)?.focus({preventScroll:true});
    const current=state.restaurants[feature];
    if (current) {
      $(".seal-value").textContent=deliveryTime(current);
      $("#featured-menu").setAttribute("aria-label",`Open menu for ${current.name}, ${estimateText(current)}`);
    }
  } catch { /* Checkout also verifies the displayed estimate. */ }
}
function refreshEstimate() {
  if (!document.hidden && !state.busy && !savingTime && state.restaurants.length && (isAdmin || state.view==="discover"))
    syncEstimates();
}
setInterval(refreshEstimate,15000);
window.addEventListener("focus",refreshEstimate);

function revealOrder() {
  if (state.view==="tracking" && matchMedia("(max-width: 940px)").matches)
    goTo($("#tracking-detail"));
}
function resetOrderFilters(group="all") {
  $("#order-search").value="";
  for (const b of document.querySelectorAll("[data-history]")) b.ariaPressed=String(b.dataset.history===group);
}
$(".order-filters").onclick=e=>{
  if (!e.target.dataset.history) return;
  for (const b of document.querySelectorAll("[data-history]")) b.ariaPressed=String(b===e.target);
  renderOrderList();
  const first=$("#order-list [data-order]");
  if (first && !$("#order-list .selected")) first.click();
};

function journeyScene(order, index) {
  const minutes=order.quote.delivery_minutes;
  const arrival=new Date(Date.parse(order.created_at)+minutes*60000);
  const delivered=index===4;
  const caption=delivered ? "Delivered at" : minutes ? "Estimated arrival" : "Order placed";
  const value=delivered ? timeLabel(order.delivery.updated_at) : minutes ?
    timeLabel(arrival)+"–"+timeLabel(+arrival+600000) : timeLabel(order.created_at);
  const extra=order.quote.busy_minutes;
  const x=69+index*50;
  return `<div class="order-journey"><div><small>${caption}</small><strong>${value}</strong>
    ${!delivered && extra ? `<small>Includes ${extra} extra min</small>` : ""}</div>
    <svg viewBox="0 0 340 80" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
      <circle cx="260" cy="21" r="12" fill="#ffda77" stroke="none"/>
      <path d="M5 60V40Q23 26 44 40Q105 -9 200 45Q280 16 334 42V60Z" fill="#c9dfc9" stroke="none"/>
      <path d="M6 60H334" stroke="#83a891"/>
      <path d="M10 60V34H42V60M6 34L12 22H40L46 34Q41 43 36 34Q31 43 26 34Q21 43 16 34Q11 43 6 34Z" fill="#fffaf0"/>
      <path d="M16 34L19 22M26 34V22M36 34L33 22M21 60V47H31V60"/>
      <path d="M300 60V35L316 22L332 35V60ZM311 60V46H321V60" fill="#fffaf0"/>
      <path d="M296 38L316 20L336 38"/>
      <path d="M69 60H269" stroke-dasharray="2 7" stroke-width="3"/>
      <path class="travel-line" d="M69 60H${x}" stroke-width="4"/>
      <g transform="translate(${x} 60)"><g class="travel-bag">
        <path d="M0 0L-6 -8H-12Q-17 -8 -17 -13L-15 -33H15L17 -13Q17 -8 12 -8H6Z" fill="#194d38"/>
        <path d="M-6 -33V-36A6 6 0 0 1 6 -36V-33M-6 -21L-1 -16L7 -25" stroke="#fffaf0"/>
      </g></g>
    </svg></div>`;
}
function animateJourney(lastStep,index) {
  if (index<0) return;
  const delta=Math.max(0,index-Math.max(0,lastStep-1))*50;
  animateChange($(".travel-bag"),[
    {transform:`translate(${-delta}px,0)`},
    {transform:`translate(${-delta*.36}px,-6px)`},
    {transform:"translate(0,0)"}],720);
  animateChange($(".travel-line"),[{strokeDasharray:"224",strokeDashoffset:String(delta)},{strokeDasharray:"224",strokeDashoffset:"0"}],700);
}

async function repeatOrder(order, rid) {
  const quote=order.quote;
  const ids=quote.restaurant_ids || [quote.restaurant_id];
  if (!rid && ids.length>1) {
    showPanel(`<div class="account-body"><h2 id="store-title">Choose one restaurant</h2>
      <p>Each basket is for a single restaurant.</p>
      ${ids.map((id,i)=>`<button class="button secondary checkout" data-again="${esc(id)}">${esc(quote.restaurant_name.split(" + ")[i] || restaurantName(id))}</button>`).join("")}</div>`);
    for (const b of panel.querySelectorAll("[data-again]")) b.onclick=()=>{
      modal.close();
      perform(b,()=>repeatOrder(order,b.dataset.again));
    };
    return;
  }
  rid=rid||ids[0];
  const menu=await api("/api/restaurants/"+encodeURIComponent(rid)+"/menu");
  const cart={}, used={}, changes=[];
  for (const line of quote.items) {
    if ((line.restaurant_id || quote.restaurant_id)!==rid) continue;
    const item=menu.items.find(i=>i.id===line.menu_item_id);
    const options=Object.keys(item?.options || {}).filter(name=>line.options?.includes(name));
    const count=(used[line.menu_item_id]||0)+line.quantity;
    if (!item?.available || count>Math.min(20,item.stock??20) ||
        options.length!==(line.options || []).length || item.name!==line.name) {
      changes.push(`${line.name} · unavailable as ordered, omitted`);
      continue;
    }
    const price=options.reduce((v,name)=>v+item.options[name],item.price);
    if (price!==line.unit_price) changes.push(`${item.name} · ${money(line.unit_price)} → ${money(price)} each`);
    used[item.id]=count;
    cart[[item.id,...options.map(encodeURIComponent)].join("~")]=line.quantity;
  }
  if (!Object.keys(cart).length) throw new Error("These items are no longer available as ordered. Browse the current menu.");
  if (Object.keys(state.cart).length) changes.push("This will replace your current basket and notes.");
  async function fill() {
    if (state.busy || state.changingRestaurant) return;
    if (modal.open) modal.close();
    const shop=state.restaurants.find(r=>r.id===rid);
    if (!shop) return toast("Restaurant unavailable. Refresh to check the latest menus.",true);
    Object.assign(shop,menu.restaurant);
    state.menus.set(rid,menu.items);
    state.restaurant=shop;
    state.menu=menu.items;
    state.cart=cart;
    $("#checkout-form").reset();
    $("#checkout-error").hidden=true;
    $("#customer").value=order.customer;
    $("#address").value=order.address;
    await setView("discover",false);
    showMarket("menu");
    history.pushState(null,"","#menu-"+rid);
    refreshDishes();
    goTo($("#basket"));
    toast("Basket ready. Check your address and total before placing the order.");
  }
  if (!changes.length) return fill();
  showPanel(`<div class="account-body"><h2 id="store-title">Review your basket</h2>
    ${changes.map(t=>`<p>${esc(t)}</p>`).join("")}
    <button class="button primary checkout" id="repeat-confirm">Use available items</button>
    <button class="button secondary checkout" id="repeat-cancel">Go back</button></div>`);
  $("#repeat-confirm").onclick=fill;
  $("#repeat-cancel").onclick=()=>modal.close();
}
$("#tracking-detail").addEventListener("click",e=>{
  const button=e.target.closest("[data-repeat]");
  if (!button || isAdmin) return;
  if (checkoutAttempt) return toast("Check your pending checkout before starting a new basket.",true);
  perform(button,async()=>{
    const {order}=await api("/api/orders/"+button.dataset.repeat);
    if (state.view==="tracking" && state.selectedOrder===order.id) await repeatOrder(order);
  });
});
