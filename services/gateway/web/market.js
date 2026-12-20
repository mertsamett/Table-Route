"use strict";

const categoryPhotos = {
  meat:"steak", chicken:"crispy", doner:"doner", pizza:"pepperoni", burger:"double",
  coffee:"cappuccino", drink:"mango", dessert:"cake", sushi:"salmon", bowl:"garden",
  pasta:"pesto", fries:"fries", bakery:"croissant", ramen:"ramen", toast:"avocado", fruit:"acai"
};
const strip=$("#categories"), query=$("#market-query");
let marketMode="home", menuPage=1;
const pageSize=4;

function drawCategories() {
  strip.innerHTML=Object.entries(categoryPhotos).map(([id,file])=>`
    <button class="category" type="button" data-category="${id}" aria-pressed="false">
      <img src="/assets/images/${file}.webp" alt="" width="92" height="92" loading="lazy">
      <span>${categoryLabels[id]}</span>
    </button>`).join("");
  updateArrows();
}
function updateArrows() {
  $("#category-prev").disabled=strip.scrollLeft<=1;
  $("#category-next").disabled=strip.scrollLeft+strip.clientWidth>=strip.scrollWidth-2;
}
strip.addEventListener("scroll",updateArrows,{passive:true});
new ResizeObserver(updateArrows).observe(strip);
for (const [dir,button] of [[1,"#category-next"],[-1,"#category-prev"]])
  $(button).onclick=()=>strip.scrollBy({left:dir*strip.clientWidth*.78,behavior:reducedMotion.matches?"instant":"smooth"});

function showMarket(mode) {
  marketMode=mode;
  menuPage=1;
  hero.hidden=mode==="menu" || !state.restaurants.length;
  $("#kitchens").hidden=hero.hidden;
  $("#directory").hidden=mode!=="home";
  $("#menu-page").hidden=mode==="home";
  $("#restaurant-cover").hidden=mode!=="menu";
  $(".menu-filters .find-dishes").hidden=mode==="results";
  $("#dish-category").hidden=mode==="results";
  $(".menu-filters").classList.toggle("global-filters",mode==="results");
  $("#back-market").textContent=mode==="results"?"← All restaurants":"← Back to restaurants";
  for (const b of strip.querySelectorAll("button"))
    b.ariaPressed=String(mode==="results" && b.dataset.category===$("#dish-category").value);
  if (mode==="menu") {
    const r=state.restaurant;
    $("#restaurant-cover").innerHTML=`<img src="${esc(restaurantPhoto(r.id))}" alt="">
      <div><span>${esc(r.cuisine)}</span><h1>${esc(r.name)}</h1>
      <p>${icon("clock")} <b data-estimate="${r.id}">${estimateText(r)}</b> <span>·</span> ${money(r.delivery_fee)} delivery</p></div>${favoriteButton(r)}`;
    document.title=r.name+" | Table & Route";
    animateChange($("#restaurant-cover"),[{opacity:.5,transform:"translateY(8px)"},{opacity:1,transform:"none"}],280);
  }
}
function marketHome(scroll=true) {
  clearFilters();
  query.value="";
  showMarket("home");
  if (state.restaurant) { renderRestaurants(); renderCart(); }
  document.title="Discover | Table & Route";
  if (scroll) {
    history.pushState(null,"","#kitchens");
    goTo($("#kitchens"));
  }
  showBasketShortcut();
}
$("#back-market").onclick=()=>marketHome();
async function marketSearch(category="",focus=false) {
  clearFilters();
  if (category) query.value="";
  $("#dish-category").value=category;
  if (!query.value.trim() && !category) return marketHome(false);
  showMarket("results");
  await searchDishes();
  if (focus) animateChange($("#menu-items"),[{opacity:.35,transform:"translateY(10px)"},{opacity:1,transform:"none"}],240);
  if (focus && marketMode==="results") goTo($("#back-market"));
}
strip.onclick=e=>{
  const b=e.target.closest("[data-category]");
  if (!b) return;
  if (b.ariaPressed==="true") return marketHome();
  marketSearch(b.dataset.category,true);
};
query.oninput=()=>marketSearch();
query.onkeydown=e=>{if (e.key==="Enter" && query.value.trim()) goTo($("#back-market"));};

function pagedDishes(rows) {
  const pages=Math.ceil(rows.length/pageSize);
  menuPage=Math.max(1,Math.min(menuPage,pages));
  const pager=$("#pages");
  pager.hidden=pages<2;
  const button=(n,text,attr="")=>`<button type="button" data-page="${n}" ${attr} ${n<1||n>pages?"disabled":""}>${text}</button>`;
  let html=button(menuPage-1,"←",'aria-label="Previous page"');
  for (let i=1;i<=pages;i++) {
    if (pages>5 && i!==1 && i!==pages && Math.abs(i-menuPage)>1) {
      if (i===2 || (i===menuPage+2 && i>2)) html+="<span>…</span>";
      continue;
    }
    html+=button(i,i,i===menuPage?'aria-current="page"':"");
  }
  pager.innerHTML=html+button(menuPage+1,"→",'aria-label="Next page"');
  return rows.slice((menuPage-1)*pageSize,menuPage*pageSize);
}
$("#pages").onclick=e=>{
  const b=e.target.closest("[data-page]");
  if (!b || b.disabled) return;
  menuPage=Number(b.dataset.page);
  refreshDishes();
  goTo($("#menu-title"));
  animateChange($("#menu-items"),[{opacity:.25,transform:"translateY(8px)"},{opacity:1,transform:"none"}],230);
};

function switchBasket(item, previous) {
  showPanel(`<div class="account-body"><h2 id="store-title">Start a new basket?</h2>
    <p>Each order is from one restaurant. Adding ${esc(item.name)} from <strong>${esc(restaurantName(item.restaurant_id))}</strong> will remove the items from ${esc(previous.map(g=>g.name).join(", "))} and clear your order notes.</p>
    <button class="button primary checkout" id="replace-basket">Replace basket</button>
    <button class="button secondary checkout" id="keep-basket">Keep current basket</button></div>`);
  $("#keep-basket").onclick=()=>modal.close();
  $("#replace-basket").onclick=()=>{
    if (state.busy || state.changingRestaurant) return;
    const chosen=variant(item.id);
    if (!chosen?.available) return showProblem(new Error("This dish is no longer available."));
    state.cart={};
    if (accountId) $("#kitchen-note").value=$("#delivery-note").value="";
    checkoutAttempt=null;
    storage.set(attemptKey,null);
    modal.close();
    changeQuantity(item.id,1,true);
    toast("New basket started with "+restaurantName(item.restaurant_id)+".");
  };
}
function chooseSavedBasket(groups) {
  showPanel(`<div class="account-body"><h2 id="store-title">Choose a restaurant</h2>
    <p>Your saved items come from different restaurants. Choose which items to keep in this basket.</p>
    ${groups.map(g=>`<button class="button secondary checkout" data-keep="${g.id}">Keep ${esc(g.name)} (${g.count})</button>`).join("")}</div>`);
  for (const b of panel.querySelectorAll("[data-keep]")) b.onclick=()=>{
    state.cart=Object.fromEntries(Object.entries(state.cart).filter(([key])=>variant(key)?.restaurant_id===b.dataset.keep));
    modal.close();
    renderCart();
    openMenu(b.dataset.keep);
  };
}
async function visitBasket() {
  if (isAdmin || !state.restaurant) return;
  if (state.view!=="discover") await setView("discover",false);
  const groups=basketGroups();
  if (groups.length>1) return chooseSavedBasket(groups);
  if (marketMode==="home") {
    if (!groups.length) {
      goTo($("#kitchens"));
      return toast("Your basket is empty. Choose a restaurant to start.");
    }
    await openMenu(groups[0].id,false);
  }
  goTo($("#basket"));
}
